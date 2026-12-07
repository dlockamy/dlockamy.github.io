import datetime as dt, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dispatch_due as d

T = dt.datetime.fromisoformat


def one(line, **kw):
    entries, errors = d.parse(line, workflows_dir=None, **kw)
    if errors:
        raise d.ScheduleError(errors[0])
    return entries


class Parse(unittest.TestCase):
    def test_line(self):
        [e] = one("2026-12-08T09:07-05:00  syndicate.yml  post=_posts/x.md variant=c dry_run=false  # note\n")
        self.assertEqual(e["workflow"], "syndicate.yml")
        self.assertEqual(e["inputs"], {"post": "_posts/x.md", "variant": "c", "dry_run": "false"})
        self.assertTrue(e["id"].startswith("20261208-1407-"))

    def test_comments_and_blanks(self):
        self.assertEqual(one("# a\n\n   # b\n"), [])

    def test_dry_run_must_be_explicit(self):
        [e] = one("2026-12-08T09:07-05:00 syndicate.yml dry_run=true")
        self.assertEqual(e["inputs"]["dry_run"], "true")
        for bad in ("2026-12-08T09:07-05:00 syndicate.yml", "2026-12-08T09:07-05:00 syndicate.yml dry_run=no"):
            with self.assertRaises(d.ScheduleError):
                one(bad)

    def test_id_is_stable_and_changes_with_the_line(self):
        a = one("2026-12-08T09:07-05:00 syndicate.yml post=a dry_run=false")[0]["id"]
        b = one("2026-12-08T09:07-05:00   syndicate.yml   post=a dry_run=false")[0]["id"]
        c = one("2026-12-08T09:07-05:00 syndicate.yml post=b dry_run=false")[0]["id"]
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)

    def test_errors(self):
        for bad in ("2026-12-08T09:07 syndicate.yml dry_run=false",          # no offset
                    "tomorrow syndicate.yml dry_run=false",
                    "2026-12-08T09:07-05:00",
                    "2026-12-08T09:07-05:00 syndicate.yml post dry_run=false",
                    "2026-12-08T09:07-05:00 syndicate.yml schedule_id=x dry_run=false"):
            with self.assertRaises(d.ScheduleError, msg=bad):
                one(bad)

    def test_bad_line_does_not_stop_the_others(self):
        entries, errors = d.parse("nonsense\n2026-12-08T09:07-05:00 syndicate.yml dry_run=false\n", workflows_dir=None)
        self.assertEqual(len(entries), 1)
        self.assertEqual(len(errors), 1)

    def test_duplicate_line(self):
        entries, errors = d.parse("2026-12-08T09:07-05:00 syndicate.yml dry_run=false\n" * 2, workflows_dir=None)
        self.assertEqual(len(entries), 1)
        self.assertIn("duplicate", errors[0])

    def test_unknown_workflow(self):
        _, errors = d.parse("2026-12-08T09:07-05:00 nope.yml dry_run=false")
        self.assertEqual(len(errors), 1)

    def test_unknown_workflow_ignored_once_old(self):
        entries, errors = d.parse("2026-11-01T09:07-05:00 nope.yml dry_run=false", now=T("2026-12-08T09:07-05:00"))
        self.assertEqual((len(entries), errors), (1, []))

    def test_real_schedule_file_parses(self):
        self.assertEqual(d.parse(open(os.path.join(d.HERE, "schedule.txt")).read())[1], [])


class Classify(unittest.TestCase):
    e = {"when": T("2026-12-08T09:07-05:00")}

    def test_states(self):
        self.assertEqual(d.classify(self.e, T("2026-12-08T09:00-05:00")), "upcoming")
        self.assertEqual(d.classify(self.e, T("2026-12-08T09:07-05:00")), "due")
        self.assertEqual(d.classify(self.e, T("2026-12-08T15:07-05:00")), "due")
        self.assertEqual(d.classify(self.e, T("2026-12-08T15:08-05:00")), "late")
        self.assertEqual(d.classify(self.e, T("2026-12-16T09:07-05:00")), "old")


class Done(unittest.TestCase):
    e = {"id": "20261208-1407-abc123"}

    def test_any_tagged_run_counts(self):
        self.assertTrue(d.find_run(self.e, [{"display_title": "Syndicate new posts [20261208-1407-abc123]"}]))
        self.assertTrue(d.find_run(self.e, [{"display_title": "Syndicate new posts [20261208-1407-abc123] (dry run)"}]))
        self.assertIsNone(d.find_run(self.e, [{"display_title": "Syndicate new posts"}, {"display_title": None}]))


class Main(unittest.TestCase):
    def test_dry_run_without_token(self):
        os.environ.pop("GH_TOKEN", None)
        self.assertEqual(d.main(["--dry-run", "--now", "2026-12-08T09:10-05:00"]), 0)

    def test_needs_token_for_real_run(self):
        os.environ.pop("GH_TOKEN", None)
        self.assertEqual(d.main([]), 1)


if __name__ == "__main__":
    unittest.main()
