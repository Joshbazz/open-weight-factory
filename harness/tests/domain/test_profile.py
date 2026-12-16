"""What a ticket asks for and what a change is, in numbers."""
import unittest

from openfactory.domain.profile import (change_profile, entropy, files_of, foreseen, history_profile, kind_of,
                                        plan_profile, text_profile)

DIFF = """diff --git a/apps/x/x/runner.py b/apps/x/x/runner.py
index 111..222 100644
--- a/apps/x/x/runner.py
+++ b/apps/x/x/runner.py
@@ -1,3 +1,4 @@
 keep
-old
+new
+more
@@ -20,2 +21,3 @@
 keep
+added
diff --git a/apps/x/tests/test_runner.py b/apps/x/tests/test_runner.py
new file mode 100644
--- /dev/null
+++ b/apps/x/tests/test_runner.py
@@ -0,0 +1,2 @@
+def test_it():
+    assert True
diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml
--- a/.github/workflows/ci.yml
+++ b/.github/workflows/ci.yml
@@ -5 +5 @@
-  a: 1
+  a: 2
diff --git a/docs/old.md b/docs/old.md
deleted file mode 100644
--- a/docs/old.md
+++ /dev/null
@@ -1 +0,0 @@
-gone
diff --git a/logo.png b/logo.png
new file mode 100644
Binary files /dev/null and b/logo.png differ
"""


class TheFilesOfADiff(unittest.TestCase):
    def test_each_file_has_its_lines_its_hunks_and_what_happened_to_it(self):
        said = [(f["path"], f["added"], f["deleted"], f["hunks"], f["status"], f["binary"]) for f in files_of(DIFF)]
        self.assertEqual(said, [("apps/x/x/runner.py", 3, 1, 2, "modified", False),
                                ("apps/x/tests/test_runner.py", 2, 0, 1, "new", False),
                                (".github/workflows/ci.yml", 1, 1, 1, "modified", False),
                                ("docs/old.md", 0, 1, 1, "deleted", False),
                                ("logo.png", 0, 0, 0, "new", True)])

    def test_a_file_is_tests_docs_config_or_source_by_where_it_is_and_what_it_is_called(self):
        kinds = {"apps/x/tests/test_a.py": "tests", "apps/x/conftest.py": "tests", "docs/a.py": "docs", "README.md": "docs",
                 "apps/x/profiles.json": "config", "apps/x/deploy/unit.service": "config", "apps/x/x/run.py": "source"}
        self.assertEqual({path: kind_of(path) for path in kinds}, kinds)


class OneChange(unittest.TestCase):
    def setUp(self):
        self.told = change_profile(DIFF, critical=(".github/*",))

    def test_scatter(self):
        self.assertEqual([self.told[k] for k in ("files", "dirs", "apps", "hunks", "hunks_per_file")], [5, 5, 4, 5, 1.0])

    def test_size_by_kind_of_file(self):
        self.assertEqual([self.told[k] for k in ("lines_added", "lines_deleted", "lines_changed", "lines_source", "lines_tests",
                                                 "lines_docs", "lines_config", "files_source", "files_new", "files_deleted", "files_binary")],
                         [6, 3, 9, 4, 2, 1, 2, 2, 2, 1, 1])

    def test_critical_files_are_counted_and_named(self):
        self.assertEqual((self.told["critical"], self.told["critical_files"]), (1, [".github/workflows/ci.yml"]))

    def test_the_composite_and_the_borrowed_bands(self):
        self.assertEqual((self.told["composite"], self.told["files_band"], self.told["lines_band"]), (10.9, "3 to 6 files", "up to 10 lines"))

    def test_the_grain_is_kept_beside_the_totals(self):
        runner = self.told["file_list"][0]
        self.assertEqual((runner["kind"], runner["app"], runner["lines"], runner["critical"]), ("source", "apps/x", 4, False))
        self.assertEqual(sum(file["lines"] for file in self.told["file_list"]), self.told["lines_changed"])

    def test_no_change_has_no_bands_and_no_spread(self):
        empty = change_profile("")
        self.assertEqual((empty["files"], empty["files_band"], empty["entropy"], empty["largest_file_share"]), (0, None, None, None))

    def test_spread_is_0_in_one_file_and_1_when_every_file_has_the_same_share(self):
        self.assertEqual([entropy([10]), entropy([5, 5, 5]), entropy([9, 1]), entropy([0, 0])], [0.0, 1.0, 0.469, None])

    def test_the_bands_edges(self):
        files = lambda n: "".join(f"diff --git a/f{i} b/f{i}\n@@ -1 +1 @@\n+x\n" for i in range(n))
        self.assertEqual([change_profile(files(n))["files_band"] for n in (1, 2, 3, 6, 7)],
                         ["1 file", "2 files", "3 to 6 files", "3 to 6 files", "7 files or more"])


class TheTicketAsWritten(unittest.TestCase):
    def test_criteria_are_the_first_level_items_under_the_heading_numbered_or_bulleted(self):
        numbered = "**What:** x\n**Acceptance Criteria:**\n\n1. one\n2. two\n    * a detail\n3. three\n  **Open questions:** none\n1. not one"
        bulleted = "**Acceptance Criteria:**\n\n* one\n* two\n\n**Technical notes:** `a/b.py` and `c.md`\n* not one"
        self.assertEqual((text_profile(numbered)["criteria"], text_profile(bulleted)["criteria"]), (3, 2))
        self.assertEqual(text_profile("Your report has STATUS / ACCEPTANCE / BLOCKERS.\n1. no heading")["criteria"], 0)

    def test_a_ticket_in_jiras_own_markup_is_read_the_same(self):
        wiki = "*What:* x\n*Acceptance Criteria:*\n\n# {{Client.update(id)}} exists; see {{apps/x/run.py}}\n# two\n# three\n*Open questions:* none\n# not one"
        told = text_profile(wiki)
        self.assertEqual((told["criteria"], told["files_named"], told["code_spans"]), (3, 1, 2))

    def test_its_length_the_files_it_names_and_its_holdouts(self):
        told = text_profile("Change `apps/x/run.py` and `README.md`.\nKeep `x`.", holdouts=4)
        self.assertEqual((told["words"], told["lines"], told["files_named"], told["code_spans"], told["holdouts"]), (6, 2, 2, 3, 4))


class ThePlanAndThePast(unittest.TestCase):
    def test_a_plan_is_counted_and_set_against_the_files_really_touched(self):
        plan = {"shards": [{"id": "a", "write_files": ["x.py", "y.py"], "constraints": ["c1"], "provides": ["p"]},
                           {"id": "b", "write_files": ["z.py"]}], "planned_by": {"planner": "claude"}}
        told = plan_profile(plan, ["x.py", "y.py", "w.py", "v.py"])
        self.assertEqual(told, {"parts": 2, "files": 3, "files_per_part": {"a": 2, "b": 1}, "constraints": 1, "provides": 1,
                                "planned_by": "claude", "file_recall": 0.5, "file_precision": 0.667})
        self.assertNotIn("file_recall", plan_profile(plan))
        held = plan_profile(plan, ["x.py", "new_test.py", "w.py"], existing_source=["x.py", "w.py"])
        self.assertEqual((held["source_recall"], held["source_missed"]), (0.5, ["w.py"]))

    def test_nothing_to_foresee_is_no_score(self):
        self.assertEqual(foreseen([], []), {"file_recall": None, "file_precision": None})

    def test_the_past_of_the_files_is_totalled_and_the_files_kept(self):
        by_file = {"a.py": {"commits": 4, "authors": ["p", "q"], "fixes": 1, "days_since_last": 3.0, "lines_at_base": 100,
                            "usually_with": ["b.py", "c.py"]},
                   "b.py": {"commits": 2, "authors": ["q"], "fixes": 0, "days_since_last": 9.5, "lines_at_base": 50, "usually_with": []},
                   "new.py": {"commits": 0, "authors": [], "fixes": 0, "days_since_last": None, "lines_at_base": 0, "usually_with": []}}
        told = history_profile(by_file)
        self.assertEqual([told[k] for k in ("files_with_history", "files_without_history", "commits", "commits_most", "authors",
                                            "fixes", "days_since_last_least", "lines_at_base", "usually_with_missing")],
                         [2, 1, 6, 4, 2, 1, 3.0, 150, ["c.py"]])
        self.assertIs(told["files"], by_file)


if __name__ == "__main__":
    unittest.main()
