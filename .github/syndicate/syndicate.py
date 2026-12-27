#!/usr/bin/env python3
"""Cross-post NEW dlockamy.com blog posts to LinkedIn, Bluesky and Mastodon.

Opt-in per post, in the post's front matter:

    syndicate: true                      # every platform that has credentials
    syndicate: [linkedin, bluesky]       # only these
    social:                              # optional per-platform text override
      linkedin: "Custom commentary"

A post with no `syndicate:` key is never posted. Only files ADDED under
`_posts/` trigger a post, so editing an old post does not re-post it.

Sub-commands
    detect        which (post, platform) pairs a push should post  -> JSON matrix
    post          post one post to one platform (or --dry-run it)
    preview       show the text each platform would get, with its length
    check-tokens  report credential health (LinkedIn token expiry, Bluesky login)

Design rules, from the 2026-10-06 Jenkins/Keycloak lockout:
  * A rejected credential (401/403) is TERMINAL. Never retried.
  * Retry only when the request provably did not land: 429 (honouring
    Retry-After) and connection errors before any response. A 5xx or a timeout
    after sending is ambiguous (the post may exist), so it is NOT retried; re-run
    the failed job by hand instead.
  * No credential value is ever printed, logged or put in an error message.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

SITE_URL = os.environ.get("SYNDICATE_SITE_URL", "https://dlockamy.com").rstrip("/")
PLATFORMS = ("linkedin", "bluesky", "mastodon")
ALIASES: dict = {}  # no aliases today; an unknown platform name is an error, not a silent skip

# LinkedIn rotates API versions (YYYYMM) and sunsets old ones after about a year.
# Override with the LINKEDIN_VERSION repository variable; a 426 means this one is gone.
LINKEDIN_VERSION_DEFAULT = "202609"
LINKEDIN_API = "https://api.linkedin.com"
BLUESKY_PDS_DEFAULT = "https://bsky.social"

# Mastodon limits differ per server; these are only the fallback when /api/v2/instance cannot be read.
MASTODON_MAX_DEFAULT = 500
MASTODON_URL_LEN_DEFAULT = 23  # a URL always counts as this many characters, however long it is
MASTODON_VISIBILITIES = ("public", "unlisted", "private", "direct")

# Limits. LinkedIn's title/description caps are not documented where we read, so
# these are deliberately conservative.
LINKEDIN_COMMENTARY_MAX = 3000
LINKEDIN_TITLE_MAX = 190
LINKEDIN_DESC_MAX = 250
BLUESKY_TEXT_MAX = 300  # graphemes; counting code points is a safe upper bound

# Preview image ("image:" in a post's front matter, the same field the page's Open Graph tags use).
# Mastodon builds its card from those tags. LinkedIn's Posts API and Bluesky do not scrape the page,
# so for them the image is fetched from the live site and uploaded.
IMAGE_MAX_BYTES = 5 * 1024 * 1024  # refuse anything bigger rather than upload it
BLUESKY_BLOB_MAX = 950_000  # Bluesky refuses blobs of about a million bytes or more
_IMAGE_MAGIC = ((b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"))

AI_NOTE_DEFAULT = "Drafted with AI assistance."


_SECRET_KEYS = (
    "LINKEDIN_ACCESS_TOKEN", "LINKEDIN_CLIENT_SECRET", "BLUESKY_APP_PASSWORD",
    "MASTODON_ACCESS_TOKEN",
)


def redact(text: str, env) -> str:
    """Belt and braces: a platform's error body must never carry one of our secrets into a log."""
    for k in _SECRET_KEYS:
        v = env.get(k) if env is not None else None
        if v and len(v) >= 4:
            text = text.replace(v, "***")
    return text


class PostError(Exception):
    """A platform call failed. The message is already credential-free."""

    def __init__(self, message: str, *, terminal: bool = True):
        super().__init__(message)
        self.terminal = terminal


# --------------------------------------------------------------------------- posts


@dataclass
class Post:
    path: str
    title: str
    date: dt.date
    excerpt: str
    ai_assisted: bool
    syndicate: Optional[set]  # None = not opted in
    overrides: dict = field(default_factory=dict)
    url: str = ""
    image: str = ""  # absolute URL of the preview image, "" when the post sets none
    variant: str = ""  # which `social_variants:` set of text this run posts; "" = the post's own `social:`


_FM_RE = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*\r?\n?(.*)\Z", re.S)


def _slugify(s: str) -> str:
    return re.sub(r"[^0-9A-Za-z]+", "-", s).strip("-").lower()


def _plain(md: str) -> str:
    """Markdown -> one line of plain text (good enough for an excerpt).

    Only removes markup. Underscores inside words (qr_glue_http), `#` in C#, and a
    lone `*` are text and are kept; the per-platform escaping handles them later.
    """
    s = re.sub(r"```.*?```", " ", md, flags=re.S)
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", s)  # images
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)  # links -> their text
    s = re.sub(r"<[^>]+>", " ", s)  # html tags
    s = s.replace("`", "")
    s = re.sub(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1", r"\2", s)  # bold
    s = re.sub(r"(?<![\w*])\*(?=\S)(.+?)(?<=\S)\*(?![\w*])", r"\1", s)  # *emphasis*
    s = re.sub(r"(?<![\w_])_(?=\S)(.+?)(?<=\S)_(?![\w_])", r"\1", s)  # _emphasis_ (not intraword)
    s = re.sub(r"(?m)^\s{0,3}(#{1,6}\s+|>\s?)", "", s)  # heading / quote markers at line start
    return re.sub(r"\s+", " ", s).strip()


def normalise_syndicate(value: Any) -> Optional[set]:
    """`true` -> all platforms, a list -> those, false/absent -> None."""
    if value is None or value is False:
        return None
    if value is True:
        return set(PLATFORMS)
    if isinstance(value, str):
        value = [v for v in re.split(r"[,\s]+", value) if v]
    chosen = set()
    for v in value:
        name = ALIASES.get(str(v).strip().lower(), str(v).strip().lower())
        if name not in PLATFORMS:
            raise ValueError(f"unknown syndication platform {v!r} (known: {', '.join(PLATFORMS)})")
        chosen.add(name)
    return chosen or None


def parse_post(path: str, text: Optional[str] = None, variant: str = "") -> Post:
    import yaml

    if text is None:
        text = Path(path).read_text(encoding="utf-8")
    m = _FM_RE.match(text)
    if not m:
        raise ValueError(f"{path}: no front matter")
    fm = yaml.safe_load(m.group(1)) or {}
    body = m.group(2)

    name = Path(path).name
    fn = re.match(r"(\d{4})-(\d{2})-(\d{2})-(.+?)\.(?:md|markdown)$", name)
    if not fn:
        raise ValueError(f"{path}: filename is not YYYY-MM-DD-slug.md")
    file_date = dt.date(int(fn.group(1)), int(fn.group(2)), int(fn.group(3)))

    # Jekyll: a front-matter `date` overrides the filename date, URL included.
    fm_date = fm.get("date")
    if isinstance(fm_date, dt.datetime):
        date = fm_date.date()
    elif isinstance(fm_date, dt.date):
        date = fm_date
    elif isinstance(fm_date, str):
        date = dt.date.fromisoformat(fm_date[:10])
    else:
        date = file_date

    title = str(fm.get("title") or "").strip()
    if not title:
        raise ValueError(f"{path}: no title")

    excerpt = _plain(str(fm.get("excerpt") or ""))
    if not excerpt:
        first = next((p for p in re.split(r"\n\s*\n", body) if _plain(p)), "")
        excerpt = _plain(first)

    social = fm.get("social") or {}
    if variant:
        # A second set of wording for the same article (`social_variants: {c: {linkedin:, bluesky:, mastodon:}}`).
        # It must be complete and must never fall back to the post's own text: a missing or partial variant would
        # otherwise re-post the first set, or the auto-generated excerpt, under the wrong name.
        variants = fm.get("social_variants") or {}
        social = variants.get(variant) if isinstance(variants, dict) else None
        if not isinstance(social, dict) or not social:
            raise ValueError(f"{path}: no social_variants.{variant} in the front matter")
        have = {ALIASES.get(k, k) for k, v in social.items() if str(v).strip()}
        missing = [pl for pl in PLATFORMS if pl not in have]
        if missing:
            raise ValueError(f"{path}: social_variants.{variant} has no text for {', '.join(missing)}")

    image = str(fm.get("image") or "").strip()
    if image and not re.match(r"https?://", image, re.I):
        image = f"{SITE_URL}/{image.lstrip('/')}"  # Jekyll: absolute_url of a site-relative path

    return Post(
        path=path,
        title=title,
        date=date,
        excerpt=excerpt,
        ai_assisted=bool(fm.get("ai_assisted")),
        syndicate=normalise_syndicate(fm.get("syndicate")),
        overrides={ALIASES.get(k, k): str(v) for k, v in social.items()},
        url=f"{SITE_URL}/posts/{date.year:04d}/{date.month:02d}/{date.day:02d}/{_slugify(fn.group(4))}/",
        image=image,
        variant=variant,
    )


# ------------------------------------------------------------------------ text utils


def truncate(text: str, limit: int, ellipsis: str = "…") -> str:
    """Cut at a word boundary to at most `limit` code points."""
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text[: max(limit - len(ellipsis), 0)]
    if " " in cut and not text[len(cut)].isspace():
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:.-") + ellipsis


_LITTLE_RESERVED = set("|{}@[]()<>#\\*_~")


def escape_little(text: str) -> str:
    """LinkedIn's `little` text format reserves these; unescaped they truncate or garble a post."""
    return "".join("\\" + c if c in _LITTLE_RESERVED else c for c in text)


def _ai_note(p: Post) -> str:
    if p.ai_assisted and os.environ.get("SYNDICATE_DISCLOSE_AI", "1") not in ("0", "false", "no"):
        return os.environ.get("SYNDICATE_AI_NOTE", AI_NOTE_DEFAULT)
    return ""


# ---------------------------------------------------------------------------- compose


def link(p: Post, platform: str) -> str:
    """The post's URL tagged with where it was shared, so analytics can tell the platforms apart.
    The bare `p.url` stays the post's identity (wait-for-live, idempotency key); only what readers click is tagged."""
    tag = f"{p.url}?utm_source={platform}&utm_medium=social"
    return f"{tag}&utm_content={p.variant}" if p.variant else tag


def compose_linkedin(p: Post, author_urn: str = "urn:li:person:EXAMPLE", thumbnail: Optional[str] = None) -> dict:
    if "linkedin" in p.overrides:
        commentary = p.overrides["linkedin"]
    else:
        parts = [p.excerpt or p.title]
        note = _ai_note(p)
        if note:
            parts.append(note)
        commentary = "\n\n".join(parts)
    commentary = truncate(commentary, LINKEDIN_COMMENTARY_MAX // 2)  # headroom for escapes
    commentary = escape_little(commentary)
    article = {
        "source": link(p, "linkedin"),
        "title": truncate(p.title, LINKEDIN_TITLE_MAX),
        "description": truncate(p.excerpt or p.title, LINKEDIN_DESC_MAX),
    }
    if thumbnail:  # an image URN from the Images API; without one the card is text only
        article["thumbnail"] = thumbnail
    return {
        "author": author_urn,
        "commentary": commentary,
        "visibility": "PUBLIC",
        "distribution": {
            "feedDistribution": "MAIN_FEED",
            "targetEntities": [],
            "thirdPartyDistributionChannels": [],
        },
        # The Posts API does NOT scrape the URL; the card's text must be supplied.
        "content": {"article": article},
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }


def compose_bluesky_text(p: Post) -> str:
    if "bluesky" in p.overrides:
        return truncate(p.overrides["bluesky"], BLUESKY_TEXT_MAX)
    note = _ai_note(p)
    tail = f"\n\n{note}" if note else ""
    head = p.title if not p.excerpt else f"{p.title}\n\n{p.excerpt}"
    room = BLUESKY_TEXT_MAX - len(tail)
    text = truncate(head, room) + tail
    return text if len(text) <= BLUESKY_TEXT_MAX else truncate(head, BLUESKY_TEXT_MAX)


def compose_bluesky_record(p: Post, now: Optional[dt.datetime] = None, thumb: Optional[dict] = None) -> dict:
    now = now or dt.datetime.now(dt.timezone.utc)
    rec = {
        "$type": "app.bsky.feed.post",
        "text": compose_bluesky_text(p),
        "createdAt": now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z",
        "langs": ["en"],
        "embed": {
            "$type": "app.bsky.embed.external",
            "external": {
                "uri": link(p, "bluesky"),
                "title": truncate(p.title, 300),
                "description": truncate(p.excerpt or p.title, 300),
            },
        },
    }
    if thumb:  # a blob from uploadBlob; without one the card is text only
        rec["embed"]["external"]["thumb"] = thumb
    return rec


def mastodon_length(text: str, url: str, url_len: int) -> int:
    """Mastodon counts every URL as a fixed length, whatever it really is."""
    return len(text.replace(url, "")) + (url_len if url in text else 0)


def compose_mastodon_text(p: Post, max_chars: int = MASTODON_MAX_DEFAULT, url_len: int = MASTODON_URL_LEN_DEFAULT) -> str:
    """Title, as much excerpt as fits, the AI note (if on), then the URL last."""
    if "mastodon" in p.overrides:
        body = p.overrides["mastodon"]
        return body if p.url in body else f"{body}\n\n{link(p, 'mastodon')}"
    note = _ai_note(p)
    tail = f"\n\n{note}" if note else ""
    head = p.title if not p.excerpt else f"{p.title}\n\n{p.excerpt}"
    room = max_chars - url_len - 2 - len(tail)  # 2 = the blank line before the URL
    return f"{truncate(head, max(room, 1))}{tail}\n\n{link(p, 'mastodon')}"


# ------------------------------------------------------------------------------ http


class Http:
    """Thin wrapper so tests can inject a fake. Never logs request headers or bodies."""

    def __init__(self):
        import requests

        self._r = requests
        self.timeout = 30

    def post(self, url, **kw):
        return self._r.post(url, timeout=self.timeout, **kw)

    def get(self, url, **kw):
        return self._r.get(url, timeout=self.timeout, **kw)

    def put(self, url, **kw):
        return self._r.put(url, timeout=self.timeout, **kw)


def _snippet(resp) -> str:
    try:
        body = resp.text or ""
    except Exception:
        body = ""
    return re.sub(r"\s+", " ", body)[:300]


def _send(http, method: str, url: str, *, retries: int = 2, sleep: Callable = time.sleep, **kw):
    """One request; retry ONLY when it provably did not land (429, connect error)."""
    import requests

    for attempt in range(retries + 1):
        try:
            resp = getattr(http, method)(url, **kw)
        except requests.exceptions.ConnectionError as e:
            if attempt < retries:
                sleep(2 * (attempt + 1))
                continue
            raise PostError(f"could not connect to {url.split('/')[2]}: {type(e).__name__}", terminal=False)
        except requests.exceptions.RequestException as e:
            # Timeout after sending is ambiguous: the post may exist. Do not retry.
            raise PostError(f"{type(e).__name__} calling {url.split('/')[2]}; NOT retried, the post may exist", terminal=True)
        if resp.status_code == 429 and attempt < retries:
            wait = 60
            try:
                wait = min(int(resp.headers.get("Retry-After", wait)), 300)
            except ValueError:
                pass
            sleep(wait)
            continue
        return resp
    raise AssertionError("unreachable")


# ------------------------------------------------------------------------------ images


def warn(msg: str) -> None:
    print(f"::warning::{msg}")
    summary(f"- warning: {msg}")


def fetch_image(p: Post, http) -> Optional[tuple]:
    """The post's preview image as (bytes, mime type), or None.

    Never raises: a card without a picture is better than a post that did not go out, so every
    problem here is a warning and the caller falls back to a text-only card. Only the site's own
    origin is fetched, and only PNG or JPEG (checked by content, not by name or header).
    """
    if not p.image:
        return None
    if not p.image.startswith(SITE_URL + "/"):
        warn(f"preview image skipped: {p.image} is not on {SITE_URL}")
        return None
    try:
        r = http.get(p.image, headers={"User-Agent": "dlockamy-syndicate/1"})
    except Exception as e:  # noqa: BLE001 - any failure is only a warning
        warn(f"preview image skipped: could not fetch {p.image} ({type(e).__name__})")
        return None
    if r.status_code != 200:
        warn(f"preview image skipped: {p.image} answered HTTP {r.status_code}")
        return None
    data = getattr(r, "content", b"")
    if not isinstance(data, (bytes, bytearray)) or not data:
        warn(f"preview image skipped: {p.image} was empty")
        return None
    if len(data) > IMAGE_MAX_BYTES:
        warn(f"preview image skipped: {len(data)} bytes is over the {IMAGE_MAX_BYTES} limit")
        return None
    mime = next((m for magic, m in _IMAGE_MAGIC if data.startswith(magic)), None)
    if mime is None:
        warn(f"preview image skipped: {p.image} is not a PNG or JPEG")
        return None
    return bytes(data), mime


def _linkedin_host(url: str) -> bool:
    u = urllib.parse.urlparse(url)
    host = (u.hostname or "").lower()
    return u.scheme == "https" and (host == "linkedin.com" or host.endswith(".linkedin.com"))


def upload_linkedin_image(img: tuple, env, http, sleep=time.sleep) -> Optional[str]:
    """Upload through LinkedIn's Images API and return the image URN, or None (with a warning)."""
    data, mime = img
    token, author = env["LINKEDIN_ACCESS_TOKEN"], env["LINKEDIN_PERSON_URN"]
    version = env.get("LINKEDIN_VERSION") or LINKEDIN_VERSION_DEFAULT
    try:
        r = _send(
            http, "post", f"{LINKEDIN_API}/rest/images?action=initializeUpload", sleep=sleep,
            headers={
                "Authorization": f"Bearer {token}",
                "Linkedin-Version": version,
                "X-Restli-Protocol-Version": "2.0.0",
                "Content-Type": "application/json",
            },
            json={"initializeUploadRequest": {"owner": author}},
        )
        if r.status_code not in (200, 201):
            warn(redact(f"LinkedIn image upload not started (HTTP {r.status_code}: {_snippet(r)}); posting a text card", env))
            return None
        value = (r.json() or {}).get("value") or {}
        upload_url, urn = value.get("uploadUrl", ""), value.get("image", "")
        if not urn.startswith("urn:li:image:") or not _linkedin_host(upload_url):
            # Never send the token to a host that is not LinkedIn's.
            warn("LinkedIn returned an unexpected upload target; posting a text card")
            return None
        u = _send(http, "put", upload_url, sleep=sleep, data=data,
                  headers={"Authorization": f"Bearer {token}", "Content-Type": mime})
        if u.status_code not in (200, 201):
            warn(redact(f"LinkedIn image upload failed (HTTP {u.status_code}); posting a text card", env))
            return None
        return urn
    except PostError as e:
        warn(redact(f"LinkedIn image upload failed ({e}); posting a text card", env))
        return None


def upload_bluesky_image(img: tuple, pds: str, jwt: str, http, sleep=time.sleep, env=None) -> Optional[dict]:
    """Upload a blob and return it for `external.thumb`, or None (with a warning)."""
    data, mime = img
    if len(data) > BLUESKY_BLOB_MAX:
        warn(f"Bluesky preview image skipped: {len(data)} bytes is over the {BLUESKY_BLOB_MAX} limit")
        return None
    try:
        r = _send(http, "post", f"{pds}/xrpc/com.atproto.repo.uploadBlob", sleep=sleep,
                  headers={"Authorization": f"Bearer {jwt}", "Content-Type": mime}, data=data)
    except PostError as e:
        warn(redact(f"Bluesky image upload failed ({e}); posting a text card", env or {}))
        return None
    if r.status_code != 200 or not (r.json() or {}).get("blob"):
        warn(redact(f"Bluesky image upload failed (HTTP {r.status_code}); posting a text card", env or {}))
        return None
    return r.json()["blob"]


# ---------------------------------------------------------------------------- clients


def post_linkedin(p: Post, env, http, sleep=time.sleep) -> str:
    token, author = env["LINKEDIN_ACCESS_TOKEN"], env["LINKEDIN_PERSON_URN"]
    version = env.get("LINKEDIN_VERSION") or LINKEDIN_VERSION_DEFAULT
    img = fetch_image(p, http)
    thumb = upload_linkedin_image(img, env, http, sleep=sleep) if img else None

    def create(thumbnail):
        return _send(
            http, "post", f"{LINKEDIN_API}/rest/posts", sleep=sleep,
            headers={
                "Authorization": f"Bearer {token}",
                "Linkedin-Version": version,
                "X-Restli-Protocol-Version": "2.0.0",
                "Content-Type": "application/json",
            },
            json=compose_linkedin(p, author, thumbnail=thumbnail),
        )

    resp = create(thumb)
    if thumb and resp.status_code in (400, 422):
        # A definite rejection means nothing was created, so this one retry cannot double-post.
        warn("LinkedIn rejected the post with a thumbnail; retrying with a text card")
        resp = create(None)
    if resp.status_code == 201:
        return resp.headers.get("x-restli-id", "(created; no id returned)")
    hint = {
        401: "the access token is expired or revoked: re-run linkedin_auth.py (tokens last 60 days)",
        403: "the token lacks w_member_social, or the app lacks the 'Share on LinkedIn' product",
        426: f"API version {version} is no longer supported: set the LINKEDIN_VERSION repository variable to a current YYYYMM",
        422: "LinkedIn rejected the post content",
    }.get(resp.status_code, "")
    raise PostError(redact(f"LinkedIn HTTP {resp.status_code}: {hint or _snippet(resp)}", env))


def post_bluesky(p: Post, env, http, sleep=time.sleep) -> str:
    pds = (env.get("BLUESKY_PDS") or BLUESKY_PDS_DEFAULT).rstrip("/")
    s = _send(http, "post", f"{pds}/xrpc/com.atproto.server.createSession", sleep=sleep,
              json={"identifier": env["BLUESKY_HANDLE"], "password": env["BLUESKY_APP_PASSWORD"]})
    if s.status_code != 200:
        raise PostError(redact(f"Bluesky login HTTP {s.status_code}: is the app password valid? ({_snippet(s)})", env))
    sess = s.json()
    img = fetch_image(p, http)
    thumb = upload_bluesky_image(img, pds, sess["accessJwt"], http, sleep=sleep, env=env) if img else None

    def create(t):
        return _send(http, "post", f"{pds}/xrpc/com.atproto.repo.createRecord", sleep=sleep,
                     headers={"Authorization": f"Bearer {sess['accessJwt']}"},
                     json={"repo": sess["did"], "collection": "app.bsky.feed.post",
                           "record": compose_bluesky_record(p, thumb=t)})

    r = create(thumb)
    if thumb and r.status_code == 400:
        warn("Bluesky rejected the post with a thumbnail; retrying with a text card")
        r = create(None)
    if r.status_code != 200:
        raise PostError(redact(f"Bluesky createRecord HTTP {r.status_code}: {_snippet(r)}", env))
    return r.json().get("uri", "(created)")



def mastodon_base(instance: str) -> str:
    """`hachyderm.io` or `https://hachyderm.io/` -> `https://hachyderm.io`. Nothing else is accepted."""
    raw = (instance or "").strip()
    if not raw:
        raise PostError("MASTODON_INSTANCE is empty")
    u = urllib.parse.urlparse(raw if "://" in raw else f"https://{raw}")
    host = (u.hostname or "").lower()
    if (u.scheme != "https" or u.path not in ("", "/") or u.username or u.password or u.query or u.fragment
            or not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", host)):
        raise PostError("MASTODON_INSTANCE must be just an https host, for example hachyderm.io")
    return f"https://{host}" + (f":{u.port}" if u.port else "")


def mastodon_limits(base: str, http) -> tuple:
    """(max characters, characters counted per URL) from the server itself; defaults if unreadable."""
    try:
        r = http.get(f"{base}/api/v2/instance")
        if r.status_code == 200:
            st = r.json()["configuration"]["statuses"]
            return int(st["max_characters"]), int(st.get("characters_reserved_per_url", MASTODON_URL_LEN_DEFAULT))
    except Exception:
        pass
    return MASTODON_MAX_DEFAULT, MASTODON_URL_LEN_DEFAULT


def post_mastodon(p: Post, env, http, sleep=time.sleep) -> str:
    base = mastodon_base(env["MASTODON_INSTANCE"])
    visibility = (env.get("MASTODON_VISIBILITY") or "public").strip().lower()
    if visibility not in MASTODON_VISIBILITIES:
        raise PostError(f"MASTODON_VISIBILITY must be one of {', '.join(MASTODON_VISIBILITIES)}")
    max_chars, url_len = mastodon_limits(base, http)
    text = compose_mastodon_text(p, max_chars, url_len)
    url = link(p, "mastodon") if link(p, "mastodon") in text else p.url
    if mastodon_length(text, url, url_len) > max_chars:
        raise PostError(f"Mastodon text is {mastodon_length(text, url, url_len)} characters, over {max_chars}")
    resp = _send(
        http, "post", f"{base}/api/v1/statuses", sleep=sleep,
        headers={
            "Authorization": f"Bearer {env['MASTODON_ACCESS_TOKEN']}",
            # Mastodon ignores a repeat of the same key for about an hour, so re-running a job
            # cannot create a second copy of the same post.
            "Idempotency-Key": hashlib.sha256((p.url + (f"#{p.variant}" if p.variant else "")).encode()).hexdigest(),
        },
        json={"status": text, "visibility": visibility, "language": "en"},
    )
    if resp.status_code == 200:
        j = resp.json()
        return j.get("url") or j.get("id") or "(created)"
    hint = {
        401: "the access token is invalid or revoked: create a new one under Preferences > Development",
        403: "the token lacks the write:statuses scope: create the application with that scope",
        422: "the server rejected the post (too long, or the text was refused)",
    }.get(resp.status_code, "")
    raise PostError(redact(f"Mastodon HTTP {resp.status_code}: {hint or _snippet(resp)}", env))


CLIENTS = {"linkedin": post_linkedin, "bluesky": post_bluesky, "mastodon": post_mastodon}
REQUIRED = {
    "linkedin": ("LINKEDIN_ACCESS_TOKEN", "LINKEDIN_PERSON_URN"),
    "bluesky": ("BLUESKY_HANDLE", "BLUESKY_APP_PASSWORD"),
    "mastodon": ("MASTODON_INSTANCE", "MASTODON_ACCESS_TOKEN"),
}


def missing_credentials(platform: str, env) -> list:
    return [k for k in REQUIRED[platform] if not env.get(k)]


# --------------------------------------------------------------------------- commands


def added_posts(before: str, after: str, repo: str = ".") -> list:
    """`_posts/` files ADDED between two commits (edits to old posts are ignored)."""
    if not before or set(before) == {"0"}:  # first push to a branch
        cmd = ["git", "show", "--name-status", "--diff-filter=A", "--format=", after]
    else:
        cmd = ["git", "diff", "--name-status", "--diff-filter=A", before, after, "--", "_posts"]
    out = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, check=True).stdout
    files = []
    for line in out.splitlines():
        status, _, path = line.partition("\t")
        if status == "A" and path.startswith("_posts/") and path.endswith((".md", ".markdown")):
            files.append(path)
    return sorted(files)


def build_matrix(paths: list, repo: str = ".", platforms: Optional[set] = None, force: bool = False, variant: str = "") -> dict:
    include = []
    for path in paths:
        p = parse_post(str(Path(repo) / path), variant=variant) if variant else parse_post(str(Path(repo) / path))
        p.path = path
        chosen = p.syndicate if p.syndicate is not None else (set(PLATFORMS) if force else None)
        if chosen is None:
            continue
        if platforms:
            chosen = chosen & platforms
        for plat in PLATFORMS:
            if plat in chosen:
                row = {"post": path, "platform": plat, "title": p.title}
                if variant:
                    row["variant"] = variant
                include.append(row)
    return {"include": include}


def wait_live(url: str, http, timeout: int = 900, interval: int = 20, sleep=time.sleep, clock=time.monotonic) -> bool:
    """A post is pushed before Pages has built it. Do not link to a 404 (or to a build that failed)."""
    deadline = clock() + timeout
    while True:
        try:
            if http.get(url, headers={"User-Agent": "dlockamy-syndicate/1"}).status_code == 200:
                return True
        except Exception:
            pass
        if clock() >= deadline:
            return False
        sleep(interval)


def summary(line: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")


def cmd_detect(a) -> int:
    variant = getattr(a, "variant", "") or ""
    if a.post:
        paths = [a.post]
        plats = {ALIASES.get(x.strip(), x.strip()) for x in a.platforms.split(",") if x.strip()} or None
        matrix = build_matrix(paths, platforms=plats, force=True, variant=variant)
    elif variant:
        print("--variant only applies to a manual run (--post)", file=sys.stderr)
        return 2
    else:
        matrix = build_matrix(added_posts(a.before, a.after))
    any_ = bool(matrix["include"])
    print(json.dumps(matrix))
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as f:
            f.write(f"matrix={json.dumps(matrix)}\nany={'true' if any_ else 'false'}\n")
    return 0


def cmd_post(a, env=None, http=None, sleep=time.sleep, clock=time.monotonic) -> int:
    env = os.environ if env is None else env
    variant = getattr(a, "variant", "") or ""
    p = parse_post(a.post, variant=variant) if variant else parse_post(a.post)
    platform = ALIASES.get(a.platform, a.platform)
    if platform not in PLATFORMS:
        print(f"unknown platform {a.platform!r}", file=sys.stderr)
        return 2
    if a.dry_run:
        print(f"[dry run] {platform} <- {p.url}" + (f" (variant {variant})" if variant else ""))
        print(f"[dry run] card image: {p.image or 'none (text-only card)'}")
        print(json.dumps(_preview_payload(p, platform), indent=2, ensure_ascii=False))
        summary(f"- {platform}: dry run, nothing posted ({p.title})")
        return 0
    miss = missing_credentials(platform, env)
    if miss:
        print(f"::warning::{platform} skipped: missing secret(s) {', '.join(miss)}")
        summary(f"- {platform}: **skipped**, secrets not set ({', '.join(miss)})")
        return 0
    http = http or Http()
    if a.wait_live and not wait_live(p.url, http, timeout=a.wait_live, sleep=sleep, clock=clock):
        print(f"::error::{p.url} is not live after {a.wait_live}s (did the Pages build fail?). Nothing was posted.")
        summary(f"- {platform}: **not posted**, {p.url} never went live")
        return 1
    try:
        ident = CLIENTS[platform](p, env, http, sleep=sleep)
    except PostError as e:
        print(f"::error::{platform}: {e}")
        summary(f"- {platform}: **FAILED**: {e}")
        return 1
    print(f"posted to {platform}: {ident}")
    summary(f"- {platform}: posted ({ident}) <- {p.url}")
    return 0


def _preview_payload(p: Post, platform: str) -> dict:
    if platform == "linkedin":
        return compose_linkedin(p)
    if platform == "bluesky":
        return compose_bluesky_record(p)
    if platform == "mastodon":
        t = compose_mastodon_text(p)
        return {"status": t, "visibility": "public", "length": mastodon_length(t, link(p, "mastodon"), MASTODON_URL_LEN_DEFAULT),
                "limit": MASTODON_MAX_DEFAULT}
    raise ValueError(f"unknown platform {platform!r}")


def cmd_preview(a) -> int:
    variant = getattr(a, "variant", "") or ""
    p = parse_post(a.post, variant=variant) if variant else parse_post(a.post)
    print(f"{p.title}\n{p.url}\nopted in: {sorted(p.syndicate) if p.syndicate else 'NO (no syndicate: key)'}\n")
    li = compose_linkedin(p)
    print(f"--- LinkedIn commentary ({len(li['commentary'])}/{LINKEDIN_COMMENTARY_MAX})\n{li['commentary']}")
    print(f"    card: {li['content']['article']['title']!r} / {li['content']['article']['description']!r}")
    if p.image:
        print(f"    card image: {p.image} (LinkedIn and Bluesky upload it when posting; Mastodon reads the page's og:image)")
    else:
        print("    card image: NONE. Set `image:` in the front matter (1200x630 PNG or JPEG under images/) or every card is text only")
    bt = compose_bluesky_text(p)
    print(f"\n--- Bluesky ({len(bt)}/{BLUESKY_TEXT_MAX})\n{bt}")
    mt = compose_mastodon_text(p)
    print(f"\n--- Mastodon ({mastodon_length(mt, link(p, "mastodon"), MASTODON_URL_LEN_DEFAULT)}/{MASTODON_MAX_DEFAULT}; the server's own limit is used when posting)\n{mt}")
    return 0


def linkedin_days_left(env, http) -> Optional[float]:
    r = http.post(
        "https://www.linkedin.com/oauth/v2/introspectToken",
        data={"client_id": env["LINKEDIN_CLIENT_ID"], "client_secret": env["LINKEDIN_CLIENT_SECRET"],
              "token": env["LINKEDIN_ACCESS_TOKEN"]},
    )
    if r.status_code != 200:
        raise PostError(redact(f"LinkedIn introspection HTTP {r.status_code}: {_snippet(r)}", env))
    j = r.json()
    if not j.get("active"):
        return 0.0
    return max((int(j["expires_at"]) - time.time()) / 86400, 0.0)


def cmd_check_tokens(a, env=None, http=None) -> int:
    """Exit 2 when something needs a human: a token near expiry, or a login that no longer works."""
    env = os.environ if env is None else env
    http = http or Http()
    problems, lines = [], []
    li_keys = ("LINKEDIN_ACCESS_TOKEN", "LINKEDIN_CLIENT_ID", "LINKEDIN_CLIENT_SECRET")
    if all(env.get(k) for k in li_keys):
        try:
            days = linkedin_days_left(env, http)
            if days is None or days <= 0:
                problems.append("LinkedIn access token is expired or revoked. Run linkedin_auth.py.")
                lines.append("linkedin: EXPIRED")
            elif days < a.warn_days:
                problems.append(f"LinkedIn access token expires in {days:.0f} days. Run linkedin_auth.py before then.")
                lines.append(f"linkedin: {days:.0f} days left (WARN)")
            else:
                lines.append(f"linkedin: {days:.0f} days left")
        except PostError as e:
            problems.append(f"Could not check the LinkedIn token: {e}")
            lines.append("linkedin: check failed")
    else:
        lines.append("linkedin: not configured")
    if all(env.get(k) for k in REQUIRED["bluesky"]):
        pds = (env.get("BLUESKY_PDS") or BLUESKY_PDS_DEFAULT).rstrip("/")
        r = http.post(f"{pds}/xrpc/com.atproto.server.createSession",
                      json={"identifier": env["BLUESKY_HANDLE"], "password": env["BLUESKY_APP_PASSWORD"]})
        if r.status_code == 200:
            lines.append("bluesky: login ok")
        else:
            problems.append(f"Bluesky login failed (HTTP {r.status_code}): the app password may have been revoked.")
            lines.append("bluesky: LOGIN FAILED")
    else:
        lines.append("bluesky: not configured")
    if all(env.get(k) for k in REQUIRED["mastodon"]):
        try:
            base = mastodon_base(env["MASTODON_INSTANCE"])
            r = http.get(f"{base}/api/v1/apps/verify_credentials", headers={"Authorization": f"Bearer {env['MASTODON_ACCESS_TOKEN']}"})
            if r.status_code == 200:
                lines.append(f"mastodon: token ok ({base.split('//')[1]})")
            else:
                problems.append(f"Mastodon token check failed (HTTP {r.status_code}): the token may have been revoked.")
                lines.append("mastodon: TOKEN REJECTED")
        except PostError as e:
            problems.append(f"Mastodon is misconfigured: {e}")
            lines.append("mastodon: MISCONFIGURED")
    else:
        lines.append("mastodon: not configured")
    print("\n".join(lines))
    for ln in lines:
        summary(f"- {ln}")
    if problems:
        report = "\n".join(f"- {x}" for x in problems)
        print("\nNEEDS ATTENTION:\n" + report)
        if a.report:
            Path(a.report).write_text(report + "\n")
        return 2
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("detect")
    d.add_argument("--before", default="")
    d.add_argument("--after", default="HEAD")
    d.add_argument("--post", help="explicit post path (manual run); bypasses 'added in this push'")
    d.add_argument("--platforms", default="", help="comma list for a manual run (blank = every platform)")
    d.add_argument("--variant", default="", help="post the named `social_variants:` text instead of `social:` (manual run only)")
    po = sub.add_parser("post")
    po.add_argument("--post", required=True)
    po.add_argument("--platform", required=True)
    po.add_argument("--dry-run", action="store_true")
    po.add_argument("--wait-live", type=int, default=0, metavar="SECONDS")
    po.add_argument("--variant", default="", help="post the named `social_variants:` text instead of `social:`")
    pr = sub.add_parser("preview")
    pr.add_argument("--post", required=True)
    pr.add_argument("--variant", default="", help="preview the named `social_variants:` text")
    ck = sub.add_parser("check-tokens")
    ck.add_argument("--warn-days", type=int, default=14)
    ck.add_argument("--report", help="write the problems to this file")
    a = ap.parse_args(argv)
    return {"detect": cmd_detect, "post": cmd_post, "preview": cmd_preview, "check-tokens": cmd_check_tokens}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
