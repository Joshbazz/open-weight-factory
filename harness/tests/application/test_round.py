"""The round's own decisions, with everything outside it made up: when a retry is spent, on what, and when it is not.

The saved rounds in tests/replay/ cover the paths real rounds took. No saved round passed its verdict and then
failed CI, so that path, and the limits on it, are checked here. Each test scripts what the judge says and what CI
says, runs the whole round, and reads what the round did: who was asked, how often, and how it ended.
"""
import unittest

from openfactory.adapters.outbound.replay import MemoryNotes
from openfactory.application.job import Ports
from openfactory.application.round import run_round
from openfactory.domain.records import CiRun, Finding, Plan, PlanPart, Ticket, Verdict
from openfactory.settings import RoundSettings
from tests.application.made_up import Judge, Pod, Repo, Store, Tests
from tests.support import P

PASS = Verdict("pass", suite_ok=True, gates_ok=True)
FIX = Verdict("fix", suite_ok=True, gates_ok=True, findings=(Finding("blocker", "a.py:3", "adds one"),))
GREEN, RED = CiRun(True, {"pytest": "success"}), CiRun(False, {"pytest": "failure"}, ("[CI pytest] tests/test_a.py::test_total",), "the CI log")
BUILT = "diff --git a/a.py b/a.py\n+built\n"
RETRIED = "diff --git a/a.py b/a.py\n+built\n+retried\n"


class TheRound(unittest.TestCase):
    def a_round(self, verdicts, ci, built=BUILT, retries=(), **settings):
        self.pod, self.tests, self.judge, self.store = Pod(built, retries), Tests(ci), Judge(*verdicts), Store()
        ports = Ports(self.pod, self.tests, self.judge, Repo(), self.store, MemoryNotes(), P)
        settings = RoundSettings(**{"review": False, "ci_at_gate": False, **settings})
        return run_round(Ticket("T-1", "repo", "base", "the ticket"), Plan((PlanPart("a", "one", ("a.py",)),)), ports, settings, "r")

    def sessions(self):
        return [r.id for r in self.pod.asked]

    def outcomes_saved(self):
        return [(args[0].passed, kwargs.get("before_ci_retry", False)) for name, args, kwargs in self.store.saved if name == "save_outcome"]

    # --------------------------------------------------------------------------------------- the plain endings

    def test_a_pass_with_green_ci_is_a_pass_and_nothing_is_retried(self):
        outcome = self.a_round([PASS], {BUILT: GREEN})
        self.assertEqual((outcome.passed, outcome.decided_by, self.sessions(), self.tests.ci_asked), (True, 1, ["r-a"], [BUILT]))
        self.assertEqual(self.outcomes_saved(), [(True, False)])

    def test_a_build_that_changed_nothing_is_a_fail_and_no_one_is_asked(self):
        outcome = self.a_round([], {}, built="")
        self.assertEqual((outcome.passed, self.judge.asked, self.tests.ci_asked, self.sessions()), (False, [], [], ["r-a"]))
        self.assertEqual([name for name, _, _ in self.store.saved], ["save_plan", "save_build", "save_outcome"])

    # ------------------------------------------------------------------------------- sent back by the judge

    def test_a_change_sent_back_gets_one_retry_and_the_second_verdict_decides(self):
        outcome = self.a_round([FIX, PASS], {RETRIED: GREEN}, retries=[RETRIED])
        self.assertEqual((outcome.passed, outcome.decided_by, self.sessions()), (True, 2, ["r-a", "r-retry"]))
        self.assertEqual([(c.revision, c.diff) for c in self.judge.asked], [(1, BUILT), (2, RETRIED)])
        self.assertEqual(self.tests.ci_asked, [RETRIED], "CI is run on the change that decides, not on the one sent back")
        self.assertIn("- [blocker] a.py:3: adds one", self.pod.asked[1].instructions)

    def test_a_change_sent_back_twice_is_not_retried_twice(self):
        outcome = self.a_round([FIX, FIX], {}, retries=[RETRIED])
        self.assertEqual((outcome.passed, outcome.decided_by, self.sessions(), self.tests.ci_asked), (False, 2, ["r-a", "r-retry"], []))

    def test_with_two_retries_allowed_a_change_sent_back_twice_is_retried_twice(self):
        third = RETRIED + "+again\n"
        outcome = self.a_round([FIX, FIX, PASS], {third: GREEN}, retries=[RETRIED, third], max_retries=2)
        self.assertEqual((len(self.sessions()), [c.revision for c in self.judge.asked]), (3, [1, 2, 3]))
        self.assertEqual((outcome.passed, outcome.decided_by), (False, 2), "the factory's rule: only the verdict after the first retry can decide")

    def test_with_no_retry_allowed_a_change_sent_back_is_a_fail_at_once(self):
        outcome = self.a_round([FIX], {}, max_retries=0)
        self.assertEqual((outcome.passed, outcome.decided_by, self.sessions()), (False, 1, ["r-a"]))

    def test_a_retry_that_changes_nothing_leaves_the_first_verdict_standing_and_asks_no_judge(self):
        outcome = self.a_round([FIX], {}, retries=["", ""], max_retries=3)
        self.assertEqual((outcome.passed, len(self.judge.asked)), (False, 1))
        self.assertEqual(self.sessions(), ["r-a", "r-retry"], "one retry: it changed nothing, so a retry of the retry would be told nothing new")
        carried = [args[1] for name, args, _ in self.store.saved if name == "save_verdict"][-1]
        self.assertEqual((carried.answer, carried.usd, bool(carried.carried_over)), ("fix", 0, True))

    # ------------------------------------------------------------------- passed by the judge, then failed by CI

    def test_a_pass_that_ci_fails_spends_the_retry_on_the_ci_failure(self):
        outcome = self.a_round([PASS, PASS], {BUILT: RED, RETRIED: GREEN}, retries=[RETRIED])
        self.assertEqual((outcome.passed, outcome.decided_by, self.sessions()), (True, 2, ["r-a", "r-retry"]))
        self.assertEqual(self.tests.ci_asked, [BUILT, RETRIED])
        self.assertEqual(self.outcomes_saved(), [(False, True), (True, False)], "the outcome before the CI retry is kept beside the final one")
        told = self.pod.asked[1].instructions
        self.assertIn("then the repo's pull-request CI failed on it", told)
        self.assertIn("[CI pytest] tests/test_a.py::test_total", told)
        self.assertIn("the CI log", told)
        self.assertNotIn("Verifier summary", told, "a CI retry is told about CI, not about a verdict that was a pass")
        retried = [args[0] for name, args, _ in self.store.saved if name == "save_retry"][0]
        self.assertEqual(retried.findings_sent, 0)

    def test_a_ci_retry_that_still_fails_ci_is_a_fail_on_the_second_revision(self):
        outcome = self.a_round([PASS, PASS], {BUILT: RED, RETRIED: RED}, retries=[RETRIED])
        self.assertEqual((outcome.passed, outcome.decided_by, self.tests.ci_asked), (False, 2, [BUILT, RETRIED]))
        self.assertEqual(self.sessions(), ["r-a", "r-retry"], "CI is retried once, not until it is green")

    def test_a_ci_retry_that_changes_nothing_leaves_the_first_revision_deciding(self):
        outcome = self.a_round([PASS], {BUILT: RED}, retries=["", ""])
        self.assertEqual((outcome.passed, outcome.decided_by, self.tests.ci_asked, len(self.judge.asked)), (False, 1, [BUILT], 1))

    def test_with_the_ci_retry_switched_off_red_ci_is_a_fail_at_once(self):
        outcome = self.a_round([PASS], {BUILT: RED}, ci_retry=False)
        self.assertEqual((outcome.passed, self.sessions(), self.outcomes_saved()), (False, ["r-a"], [(False, False)]))

    def test_with_no_retry_allowed_red_ci_is_a_fail_at_once(self):
        outcome = self.a_round([PASS], {BUILT: RED}, max_retries=0)
        self.assertEqual((outcome.passed, self.sessions()), (False, ["r-a"]))

    def test_the_retry_is_not_spent_twice(self):
        """Sent back by the judge, retried, passed, and then CI fails: the one retry is gone."""
        outcome = self.a_round([FIX, PASS], {RETRIED: RED}, retries=[RETRIED])
        self.assertEqual((outcome.passed, outcome.decided_by, self.sessions(), self.tests.ci_asked), (False, 2, ["r-a", "r-retry"], [RETRIED]))

    def test_with_ci_not_required_ci_is_never_run(self):
        outcome = self.a_round([PASS], {}, ci_after_pass=False)
        self.assertEqual((outcome.passed, self.tests.ci_asked), (True, []))
