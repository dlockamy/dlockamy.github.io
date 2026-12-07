# Scheduled posts, started by Jenkins

GitHub's cron started this repo's scheduled workflows 6 to 15 hours late from mid-October to December 2026, and
skipped the 23 Nov run entirely. A `workflow_dispatch` starts within seconds. So **Sol's Jenkins keeps the clock**
and GitHub Actions still does the work (merging, the Pages rebuild, cross-posting, and every platform secret).

| Piece | What it does |
|---|---|
| `schedule.txt` | One line per scheduled run: time with UTC offset, workflow file, inputs |
| `dispatch_due.py` | Dispatches each due line once; standard library only |
| `../Jenkinsfile.release` | Runs the script every 10 minutes on `master`; on PRs it runs the tests and a dry run |

**Schedule a post:** arm the PR with the `scheduled-publish` label and add a line, for example
`2026-12-08T09:07-05:00  scheduled-publish.yml  pr=33 dry_run=false`. Every line must say `dry_run=false` or
`dry_run=true`. Merge that to `master`. Jenkins dispatches it within about
10 minutes of the time.

**Cancel:** remove the line, or remove the label from the PR (the publish script then does nothing).

**How it knows a line already ran:** each dispatch passes `schedule_id`, the workflow puts it in its run name
(`Scheduled publish [20261208-1407-ab12cd]`), and the script looks for that run on GitHub. Any run with the tag
counts, dry runs included, so every line is dispatched once.

**Missed lines:** a line more than 6 hours late is not dispatched (a morning post going out at night is the
problem this fixes). The Jenkins build turns UNSTABLE and says which line, until the line is edited or removed.

**A bad line** (typo, unknown workflow, duplicate) is reported and skipped; the other lines still run, and the
build fails so it shows up.

**Publishing safety:** the publish script refuses PRs from forks and merges only the exact commit it checked.

**Jenkins side:** nothing to configure. Sol's `dlockamy.release` organization folder discovers
`Jenkinsfile.release`, and the job uses the existing `github-token` credential, bound on `master` only (PR builds do a token-free dry run). The cron is registered after the
first `master` build. Jenkins' daily health check reports a red `master` build.

Run locally: `GH_TOKEN=$(gh auth token) python3 .jenkins/dispatch_due.py --dry-run`. Tests:
`python3 -m unittest discover -s .jenkins -p "test_*.py"`.

**Known follow-ups (from the PR #35 reviews):** a fine-grained token limited to this repo instead of the
all-orgs `github-token`; stop the `.release` folder's builds writing GitHub commit statuses (every 10-minute build
sets one on the `master` head, and GitHub caps statuses per commit); add this job to the Jenkins health check's
"scheduled" list so a cron that stops firing is noticed.
