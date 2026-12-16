"""The reviewers and the fix, with a made-up pod: how a reviewer's answer is read, and what a fix may do."""
import json
import unittest
from dataclasses import replace

from openfactory.application.review import fix, review
from openfactory.domain.records import Change, Plan, PlanPart, ReviewFinding, SessionResult, Ticket
from openfactory.settings import RoundSettings
from tests.application.made_up import Pod, Repo, Tests
from tests.support import a_job

FILE = "def total(xs):\n    return sum(xs) + 1\n"
T = Ticket("T-1", "repo", "base", "The total is the sum of the amounts and nothing else.", app="app")
PLAN = Plan((PlanPart("a", "money", ("app.py",)), PlanPart("b", "orders", ("orders.py",))))
WAS = Change(1, "diff --git a/app.py b/app.py\n+built\n")
FIXED = WAS.diff + "+fixed\n"
FINDING = {"severity": "blocker", "file": "repo/app.py", "line": 2, "code": "return sum(xs) + 1", "ticket": "the sum of the amounts and nothing else",
           "problem": "adds one", "scenario": "total([1, 2]) gives 4, the ticket says 3"}
KEPT = (ReviewFinding(1, "blocker", "app.py", 2, "return sum(xs) + 1", "the sum", "adds one", "total([1, 2]) gives 4"),)


class Reads(Repo):
    def read(self, path):
        return FILE if path == "app.py" else None


def said(report="", review_file=""):
    return SessionResult("x", 0, "completed", 60, "", report=report, review_file=review_file)


class TheReviewers(unittest.TestCase):
    def review(self, a, b):
        self.pod = Pod(then=[a, b])
        return review(a_job(T, PLAN, "r", self.pod, repo=Reads()), WAS)

    def test_one_reviewer_per_part_all_started_together_on_the_change(self):
        reviewed = self.review(said(json.dumps({"findings": [FINDING]})), said(json.dumps({"findings": []})))
        self.assertEqual([(r.id, r.role, r.start_diff) for r in self.pod.asked], [("r-subverify-a", "review", WAS.diff), ("r-subverify-b", "review", WAS.diff)])
        self.assertEqual(([f.problem for f in reviewed.kept], sorted(reviewed.sessions)), (["adds one"], ["a", "b"]))
        self.assertEqual(reviewed.per_part, {"a": {"raised": 1, "kept": 1, "parsed": True, "partial": False}, "b": {"raised": 0, "kept": 0, "parsed": True, "partial": False}})

    def test_a_reviewer_cut_off_before_its_report_is_read_from_what_it_saved(self):
        reviewed = self.review(said("ran out of time", review_file=json.dumps({"findings": [FINDING, dict(FINDING, severity="note")]})), said("nothing to say"))
        self.assertEqual(reviewed.per_part, {"a": {"raised": 2, "kept": 1, "parsed": True, "partial": True}, "b": {"raised": 0, "kept": 0, "parsed": False, "partial": False}})
        self.assertEqual([(d["part"], d["why"]) for d in reviewed.dropped], [("a", "no severity of blocker or should_fix")])

    def test_an_answer_whose_findings_are_not_a_list_raises_nothing(self):
        reviewed = self.review(said(json.dumps({"findings": "none found"})), said(json.dumps({"findings": None})))
        self.assertEqual((reviewed.kept, [p["raised"] for p in reviewed.per_part.values()], [p["parsed"] for p in reviewed.per_part.values()]), ((), [0, 0], [True, True]))


class HowManyReviewers(unittest.TestCase):
    """The number of reviewers is a setting of the round: shares x reviewers on each."""

    def review(self, answers, **settings):
        self.pod = Pod(then=answers)
        job = a_job(T, PLAN, "r", self.pod, repo=Reads())
        return review(replace(job, settings=RoundSettings(**settings)), WAS)

    def test_one_reviewer_on_the_whole_change(self):
        reviewed = self.review([said(json.dumps({"findings": [FINDING]}))], review_split="whole")
        self.assertEqual(([r.id for r in self.pod.asked], sorted(reviewed.sessions), sorted(reviewed.per_part)), (["r-subverify-all"], ["all"], ["all"]))
        told = self.pod.asked[0].instructions
        self.assertIn("You are one of 1 checkers", told)
        self.assertIn("Your part: the whole change\nIts files: app.py, orders.py", told)
        self.assertEqual(len(reviewed.kept), 1)

    def test_two_reviewers_on_each_part_and_what_both_find_is_one_finding(self):
        found, nothing = said(json.dumps({"findings": [FINDING]})), said(json.dumps({"findings": []}))
        reviewed = self.review([found, found, nothing, nothing], reviewers_each=2)
        self.assertEqual([r.id for r in self.pod.asked], ["r-subverify-a", "r-subverify-a-2", "r-subverify-b", "r-subverify-b-2"])
        self.assertIn("You are one of 4 checkers", self.pod.asked[0].instructions)
        self.assertEqual((len(reviewed.kept), reviewed.kept[0].part, reviewed.kept[0].also[0]["lens"]), (1, "a", "a-2"))
        self.assertEqual((len(reviewed.duplicates), [p["kept"] for p in reviewed.per_part.values()]), (1, [1, 1, 0, 0]))

    def test_the_default_is_one_reviewer_per_part_told_how_many_parts_there_are(self):
        reviewed = self.review([said(json.dumps({"findings": []}))] * 2)
        self.assertEqual(sorted(reviewed.sessions), ["a", "b"])
        self.assertIn("You are one of 2 checkers", self.pod.asked[0].instructions)
        self.assertIn("built by 2 builders", self.pod.asked[0].instructions)


class TheFix(unittest.TestCase):
    def fix(self, then, red=None, findings=KEPT):
        self.pod, self.tests, self.repo = Pod(then=then), Tests(red=red), Repo()
        return fix(a_job(T, PLAN, "r", self.pod, self.tests, self.repo, with_ci=False), WAS, findings)

    def test_with_no_findings_no_session_is_started(self):
        fixed = self.fix([], findings=())
        self.assertEqual((fixed.change, fixed.sent, fixed.changed, self.pod.asked), (WAS, 0, False, []))

    def test_a_fix_that_keeps_the_suite_green_is_kept_with_what_it_said_of_each_finding(self):
        report = json.dumps({"results": [{"n": 1, "outcome": "fixed"}, {"n": "2", "outcome": "not_reproduced"}, {"n": "x", "outcome": "fixed"}, "not a result", {"outcome": "fixed"}]})
        fixed = self.fix([SessionResult("r-partfix", 0, "completed", 60, FIXED, report=report)])
        self.assertEqual((fixed.change, fixed.sent, fixed.changed, fixed.reverted, fixed.outcomes), (Change(1, FIXED), 1, True, False, {1: "fixed", 2: "not_reproduced"}))
        self.assertEqual((self.pod.asked[0].id, self.pod.asked[0].role, self.pod.asked[0].start_diff), ("r-partfix", "fix", WAS.diff))
        self.assertTrue(fixed.gate.result.green)

    def test_a_fix_that_changes_nothing_is_recorded_as_sent_and_unchanged(self):
        fixed = self.fix([""])
        self.assertEqual((fixed.change, fixed.sent, fixed.changed, fixed.gate, self.tests.suites), (WAS, 1, False, None, []))

    def test_a_fix_still_red_after_its_one_repair_is_thrown_away(self):
        still_red = FIXED + "+repaired\n"
        fixed = self.fix([FIXED, still_red], red={FIXED: ("t::a",), still_red: ("t::a",)})
        self.assertEqual((fixed.change, fixed.changed, fixed.reverted, fixed.sent), (WAS, True, True, 1))
        self.assertEqual(([r.role for r in self.pod.asked], fixed.gate.result.repaired, fixed.gate.result.new_failures), (["fix", "repair"], True, ("t::a",)))

    def test_a_fix_made_green_by_its_repair_is_kept_as_repaired(self):
        repaired = FIXED + "+repaired\n"
        fixed = self.fix([FIXED, repaired], red={FIXED: ("t::a",)})
        self.assertEqual((fixed.change, fixed.changed, fixed.reverted, self.pod.asked[1].id), (Change(1, repaired), True, False, "r-repair"))
