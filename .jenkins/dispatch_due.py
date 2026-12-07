#!/usr/bin/env python3
"""Start the blog's GitHub workflows on time, from Sol's Jenkins (Jenkinsfile.release).

GitHub's own cron starts this repo's scheduled workflows 6 to 15 hours late, and sometimes not at all, while a
workflow_dispatch starts within seconds. So the schedule lives in .jenkins/schedule.txt, Jenkins runs this every
10 minutes, and each entry is dispatched once, as soon as it is due.

Standard library only.

  python3 .jenkins/dispatch_due.py              # dispatch what is due (needs GH_TOKEN)
  python3 .jenkins/dispatch_due.py --dry-run    # say what it would do; dispatches nothing (GH_TOKEN optional)

Exit codes: 0 fine, 1 error (bad schedule line, API failure), 3 an entry was missed (due more than MAX_LATE ago
and never dispatched; edit or remove its line).

"Already done" is read back from GitHub, not kept here: every dispatch carries schedule_id=<id>, the workflows put
it in their run name ("... [<id>]"), and an entry counts as done once a non-dry-run run with that name exists.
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


def parse(text, workflows_dir=os.path.join(ROOT, ".github", "workflows")):
    """Return a list of entries: {line, when, workflow, inputs, id}."""
    out = []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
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
        if workflows_dir and not os.path.isfile(os.path.join(workflows_dir, wf)):
            raise ScheduleError(f"line {n}: no workflow .github/workflows/{wf}")
        inputs = {}
        for kv in parts[2:]:
            if "=" not in kv:
                raise ScheduleError(f"line {n}: expected key=value, got {kv!r}")
            k, v = kv.split("=", 1)
            inputs[k] = v
        if "schedule_id" in inputs:
            raise ScheduleError(f"line {n}: schedule_id is set by this script")
        inputs.setdefault("dry_run", "false")
        digest = hashlib.sha1(" ".join(parts).encode()).hexdigest()[:6]
        sid = when.astimezone(dt.timezone.utc).strftime("%Y%m%d-%H%M") + "-" + digest
        out.append(dict(line=n, when=when, workflow=wf, inputs=inputs, id=sid))
    return out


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


def is_done(entry, runs):
    tag = f"[{entry['id']}]"
    return any(tag in (r.get("display_title") or "") and "(dry run)" not in (r.get("display_title") or "") for r in runs)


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
    try:
        entries = parse(open(a.schedule).read())
    except ScheduleError as e:
        print(f"dispatch: schedule error: {e}", file=sys.stderr)
        return 1
    say = lambda m: print(f"dispatch: {m}")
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
        if is_done(e, runs_since(e, token)):
            say(f"done: {label}")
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
    return 3 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
