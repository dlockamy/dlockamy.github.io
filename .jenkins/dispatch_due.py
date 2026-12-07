#!/usr/bin/env python3
"""Start the blog's GitHub workflows on time, from Sol's Jenkins (Jenkinsfile.release).

GitHub's own cron starts this repo's scheduled workflows 6 to 15 hours late, and sometimes not at all, while a
workflow_dispatch starts within seconds. So the schedule lives in .jenkins/schedule.txt, Jenkins runs this every
10 minutes, and each entry is dispatched once, as soon as it is due.

Standard library only.

  python3 .jenkins/dispatch_due.py              # dispatch what is due (needs GH_TOKEN)
  python3 .jenkins/dispatch_due.py --dry-run    # say what it would do; dispatches nothing (GH_TOKEN optional)

Exit codes: 0 fine, 1 error (a bad schedule line or an API failure; the other lines are still processed),
3 an entry was missed (due more than MAX_LATE ago and never dispatched; edit or remove its line).

"Already done" is read back from GitHub, not kept here: every dispatch carries schedule_id=<id>, the workflows put
it in their run name ("... [<id>]"), and an entry counts as done once any run with that tag exists (dry runs
included, so a dry_run=true line is dispatched once, like any other). Only this script sets schedule_id.
"""
import argparse, datetime as dt, hashlib, json, os, sys, urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
REPO = os.environ.get("REPO", "dlockamy/dlockamy.github.io")
REF = os.environ.get("REF", "master")
MAX_LATE = dt.timedelta(hours=float(os.environ.get("MAX_LATE_HOURS", "6")))
FORGET_AFTER = dt.timedelta(days=7)          # entries older than this are ignored entirely
API = "https://api.github.com"


class ScheduleError(Exception):
    pass


def parse_line(raw, n, workflows_dir=None, now=None):
    """Parse one schedule line. Returns None for blank or comment lines; raises ScheduleError when it is bad.
    The workflow file is only checked for lines that are not yet old (so deleting a workflow later does not
    break the schedule for its old lines)."""
    line = raw.split("#", 1)[0].strip()
    if not line:
        return None
    parts = line.split()
    if len(parts) < 2:
        raise ScheduleError(f"line {n}: need at least a time and a workflow: {raw!r}")
    try:
        when = dt.datetime.fromisoformat(parts[0])
    except ValueError:
        raise ScheduleError(f"line {n}: bad time {parts[0]!r} (use e.g. 2026-12-08T09:07-05:00)")
    if when.tzinfo is None:
        raise ScheduleError(f"line {n}: time {parts[0]!r} has no UTC offset (use -05:00 for EST, -04:00 for EDT)")
    wf = parts[1]
    inputs = {}
    for kv in parts[2:]:
        if "=" not in kv:
            raise ScheduleError(f"line {n}: expected key=value, got {kv!r}")
        k, v = kv.split("=", 1)
        inputs[k] = v
    if "schedule_id" in inputs:
        raise ScheduleError(f"line {n}: schedule_id is set by this script")
    if inputs.get("dry_run") not in ("true", "false"):
        raise ScheduleError(f"line {n}: say dry_run=false (posts for real) or dry_run=true on every line")
    digest = hashlib.sha1(" ".join(parts).encode()).hexdigest()[:6]
    sid = when.astimezone(dt.timezone.utc).strftime("%Y%m%d-%H%M") + "-" + digest
    entry = dict(line=n, when=when, workflow=wf, inputs=inputs, id=sid)
    if workflows_dir and (now is None or classify(entry, now) != "old") \
            and not os.path.isfile(os.path.join(workflows_dir, wf)):
        raise ScheduleError(f"line {n}: no workflow .github/workflows/{wf}")
    return entry


def parse(text, workflows_dir=os.path.join(ROOT, ".github", "workflows"), now=None):
    """Return (entries, errors). A bad line is reported and skipped; it never stops the other lines."""
    entries, errors, seen = [], [], {}
    for n, raw in enumerate(text.splitlines(), 1):
        try:
            e = parse_line(raw, n, workflows_dir, now)
        except ScheduleError as err:
            errors.append(str(err))
            continue
        if e is None:
            continue
        if e["id"] in seen:
            errors.append(f"line {n}: duplicate of line {seen[e['id']]}")
            continue
        seen[e["id"]] = n
        entries.append(e)
    return entries, errors


def classify(entry, now):
    """upcoming | due | late (past MAX_LATE, check whether it was missed) | old (ignore)."""
    age = now - entry["when"]
    if age < dt.timedelta(0):
        return "upcoming"
    if age <= MAX_LATE:
        return "due"
    if age <= FORGET_AFTER:
        return "late"
    return "old"


def gh(method, path, token, body=None):
    req = urllib.request.Request(API + path, method=method, data=None if body is None else json.dumps(body).encode())
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    req.add_header("Authorization", f"Bearer {token}")
    if body is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read()
            return r.status, (json.loads(data) if data else None)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{method} {path}: HTTP {e.code}: {e.read().decode(errors='replace')[:300]}")


def find_run(entry, runs):
    """The run this entry already started, if any (dry runs count too)."""
    tag = f"[{entry['id']}]"
    return next((r for r in runs if tag in (r.get("display_title") or "")), None)


def runs_since(entry, token):
    since = (entry["when"] - dt.timedelta(days=1)).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    q = urllib.parse.urlencode({"event": "workflow_dispatch", "created": f">={since}", "per_page": 100})
    _, data = gh("GET", f"/repos/{REPO}/actions/workflows/{entry['workflow']}/runs?{q}", token)
    return data.get("workflow_runs", [])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--schedule", default=os.path.join(HERE, "schedule.txt"))
    ap.add_argument("--now", help="pretend it is this time (ISO 8601 with offset); for testing")
    a = ap.parse_args(argv)
    now = dt.datetime.fromisoformat(a.now) if a.now else dt.datetime.now(dt.timezone.utc)
    token = os.environ.get("GH_TOKEN", "")
    if not token and not a.dry_run:
        print("dispatch: GH_TOKEN is not set", file=sys.stderr)
        return 1
    say = lambda m: print(f"dispatch: {m}")
    entries, errors = parse(open(a.schedule).read(), now=now)
    for err in errors:
        say(f"ERROR in schedule: {err}")
    say(f"{len(entries)} entries, now {now.isoformat(timespec='minutes')}{' (dry run)' if a.dry_run else ''}")
    missed = 0
    for e in entries:
        state = classify(e, now)
        label = f"line {e['line']} {e['when'].isoformat(timespec='minutes')} {e['workflow']} {e['inputs']} [{e['id']}]"
        if state in ("upcoming", "old"):
            if state == "upcoming":
                say(f"upcoming: {label}")
            continue
        if not token:
            say(f"{state} (no token, cannot check GitHub): {label}")
            continue
        try:
            run = find_run(e, runs_since(e, token))
            if run:
                say(f"done ({run.get('status')}/{run.get('conclusion')}, {run.get('html_url')}): {label}")
                continue
            if state == "late":
                say(f"MISSED (due over {MAX_LATE} ago, never dispatched; edit or remove the line): {label}")
                missed += 1
                continue
            if a.dry_run:
                say(f"would dispatch now: {label}")
                continue
            status, _ = gh("POST", f"/repos/{REPO}/actions/workflows/{e['workflow']}/dispatches", token,
                           {"ref": REF, "inputs": {**e["inputs"], "schedule_id": e["id"]}})
            say(f"dispatched (HTTP {status}): {label}")
        except (RuntimeError, OSError) as err:
            say(f"ERROR on {label}: {err}")
            errors.append(str(err))
    if errors:
        return 1
    return 3 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
