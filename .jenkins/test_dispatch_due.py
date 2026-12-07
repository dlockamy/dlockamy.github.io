import datetime as dt, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dispatch_due as d

T = dt.datetime.fromisoformat


class Parse(unittest.TestCase):
    def test_line(self):
        [e] = d.parse("2026-12-08T09:07-05:00  syndicate.yml  post=_posts/x.md variant=c  # note\n", workflows_dir=None)
        self.assertEqual(e["workflow"], "syndicate.yml")
        self.assertEqual(e["inputs"], {"post": "_posts/x.md", "variant": "c", "dry_run": "false"})
        self.assertTrue(e["id"].startswith("20261208-1407-"))

    def test_comments_and_blanks(self):
        self.assertEqual(d.parse("# a\n\n   # b\n", workflows_dir=None), [])

    def test_explicit_dry_run_kept(self):
        [e] = d.parse("2026-12-08T09:07-05:00 syndicate.yml dry_run=true", workflows_dir=None)
        self.assertEqual(e["inputs"]["dry_run"], "true")

    def test_id_is_stable_and_changes_with_the_line(self):
        a = d.parse("2026-12-08T09:07-05:00 syndicate.yml post=a", workflows_dir=None)[0]["id"]
        b = d.parse("2026-12-08T09:07-05:00   syndicate.yml   post=a", workflows_dir=None)[0]["id"]
        c = d.parse("2026-12-08T09:07-05:00 syndicate.yml post=b", workflows_dir=None)[0]["id"]
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)

    def test_errors(self):
        for bad in ("2026-12-08T09:07 syndicate.yml",          # no offset
                    "tomorrow syndicate.yml",
                    "2026-12-08T09:07-05:00",
                    "2026-12-08T09:07-05:00 syndicate.yml post",
                    "2026-12-08T09:07-05:00 syndicate.yml schedule_id=x"):
            with self.assertRaises(d.ScheduleError, msg=bad):
                d.parse(bad, workflows_dir=None)

    def test_unknown_workflow(self):
        with self.assertRaises(d.ScheduleError):
            d.parse("2026-12-08T09:07-05:00 nope.yml")

    def test_real_schedule_file_parses(self):
        d.parse(open(os.path.join(d.HERE, "schedule.txt")).read())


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

    def test_matches_real_run_only(self):
        self.assertTrue(d.is_done(self.e, [{"display_title": "Syndicate new posts [20261208-1407-abc123]"}]))
        self.assertFalse(d.is_done(self.e, [{"display_title": "Syndicate new posts [20261208-1407-abc123] (dry run)"}]))
        self.assertFalse(d.is_done(self.e, [{"display_title": "Syndicate new posts"}, {"display_title": None}]))


class Main(unittest.TestCase):
    def test_dry_run_without_token(self):
        os.environ.pop("GH_TOKEN", None)
        self.assertEqual(d.main(["--dry-run", "--now", "2026-12-08T09:10-05:00"]), 0)

    def test_needs_token_for_real_run(self):
        os.environ.pop("GH_TOKEN", None)
        self.assertEqual(d.main([]), 1)


if __name__ == "__main__":
    unittest.main()
