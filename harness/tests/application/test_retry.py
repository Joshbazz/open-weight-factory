"""The retry stage, with a made-up pod: when a retry's work is kept, when it is thrown away, and what it is told."""
import unittest

from openfactory.application.retry import CARRIED_FAILED, CARRIED_UNCHANGED, LEFT_RED, retry, what_to_protect, what_was_kept
from openfactory.domain.records import Change, CheckResult, CiRun, Finding, Plan, PlanPart, SessionResult, TestList, Ticket, Verdict
from tests.application.made_up import Pod, Repo, Tests
from tests.support import a_job

T = Ticket("T-1", "repo", "base", "the ticket", app="app")
PLAN = Plan((PlanPart("a", "one", ("app/a.py",)),))
WAS = Change(1, "diff --git a/app/a.py b/app/a.py\n+built\n")
FIRST, SECOND = WAS.diff + "+first try\n", WAS.diff + "+second try\n"
SENT_BACK = Verdict("fix", True, True, findings=(Finding("blocker", "app/a.py:3", "adds one"), Finding("should_fix", "app/a.py:9", "no test")),
                    raw={"summary": "close", "criteria": [{"status": "met", "criterion": "totals are sums", "evidence": "test_total"},
                                                          {"status": "unmet", "criterion": "refunds are negative", "evidence": "no test"}]})


class ARetry(unittest.TestCase):
    def retry(self, then, red=None, ci_failure=None, lists=None):
        self.pod, self.tests = Pod(then=then), Tests(red=red, lists=lists)
        self.job = a_job(T, PLAN, "r", self.pod, self.tests, Repo(), with_ci=False)
        return retry(self.job, WAS, CheckResult(10, (), junit="standing"), SENT_BACK, ci_failure)

    def test_work_that_keeps_the_suite_green_is_the_next_revision(self):
        tried = self.retry([FIRST])
        self.assertEqual((tried.change, tried.carried_over, tried.findings_sent), (Change(2, FIRST), "", 2))
        self.assertEqual([(a.name, a.changed, a.red, a.why) for a in tried.attempts], [("retry", True, (), "")])
        told = self.pod.asked[0]
        self.assertEqual((told.id, told.role, told.start_diff), ("r-retry", "retry", WAS.diff))
        for line in ("Verifier summary: close", "- [blocker] app/a.py:3: adds one", "- [should_fix] app/a.py:9: no test",
                     "- criterion unmet: refunds are negative (no test)", "- criterion met: totals are sums"):
            self.assertIn(line, told.instructions)
        self.assertNotIn("- criterion met: totals are sums (test_total)", told.instructions, "a met criterion is something to keep, not something to fix")

    def test_work_that_leaves_tests_failing_is_thrown_away_and_one_fresh_session_is_told_why(self):
        failing = tuple(f"tests/test_a.py::t{n:02}" for n in range(30))
        tried = self.retry([FIRST, SECOND], red={FIRST: failing})
        self.assertEqual((tried.change, tried.carried_over), (Change(2, SECOND), ""))
        self.assertEqual([(a.name, a.changed, a.why, a.diff) for a in tried.attempts], [("retry", True, LEFT_RED, FIRST), ("retryb", True, "", SECOND)])
        self.assertEqual(tried.attempts[0].red, failing)
        second = self.pod.asked[1]
        self.assertEqual((second.id, second.start_diff), ("r-retryb", WAS.diff), "the second attempt starts from the change before the retry")
        self.assertIn(LEFT_RED, second.instructions)
        self.assertIn("  tests/test_a.py::t24\n", second.instructions)
        self.assertNotIn("tests/test_a.py::t25", second.instructions, "it is shown the first twenty-five")
        self.assertNotIn(LEFT_RED, self.pod.asked[0].instructions)

    def test_two_attempts_that_fail_leave_the_change_and_its_verdict_as_they_were(self):
        tried = self.retry([FIRST, SECOND], red={FIRST: ("t::a",), SECOND: ("t::b",)})
        self.assertEqual((tried.change, tried.carried_over, len(tried.attempts), len(self.pod.asked)), (Change(2, WAS.diff), CARRIED_FAILED, 2, 2))
        self.assertEqual(tried.gate.before.new_failures, ("t::b",), "the last check that ran is kept")

    def test_a_session_that_ended_early_with_nothing_changed_is_tried_once_more(self):
        lost = SessionResult("r-retry", 1, "server lost", 30, "")
        tried = self.retry([lost, SECOND])
        self.assertEqual([a.why for a in tried.attempts], ["its session ended early (server lost) and changed nothing", ""])
        self.assertEqual(tried.change, Change(2, SECOND))

    def test_a_session_that_ended_early_but_left_green_work_is_kept(self):
        tried = self.retry([SessionResult("r-retry", 1, "server lost", 30, FIRST)])
        self.assertEqual((tried.change, [a.why for a in tried.attempts]), (Change(2, FIRST), [""]))

    def test_a_retry_that_finished_and_changed_nothing_is_not_tried_again(self):
        tried = self.retry([""])
        self.assertEqual((tried.change, tried.carried_over, len(self.pod.asked), self.tests.suites), (Change(2, WAS.diff), CARRIED_UNCHANGED, 1, []))
        self.assertEqual([(a.changed, a.why) for a in tried.attempts], [(False, "")])

    def test_a_retry_for_a_ci_failure_is_told_about_ci_and_counts_no_findings(self):
        ci = CiRun(False, {"pytest": "failure"}, tuple(f"[CI pytest] t::{n:02}" for n in range(45)), "the CI log")
        for then, red in (([FIRST], None), ([FIRST, SECOND], {FIRST: ("t::a",), SECOND: ("t::b",)})):
            tried = self.retry(then, red=red, ci_failure=ci)
            self.assertEqual(tried.findings_sent, 0)
        told = self.pod.asked[0].instructions
        self.assertIn("  [CI pytest] t::39\n", told + "\n")
        self.assertNotIn("[CI pytest] t::40", told, "the first forty are named")
        self.assertNotIn("- [blocker]", told)

    def test_what_a_retry_must_keep_working_and_what_became_of_it(self):
        change = Change(1, "diff --git a/app/pkg/a.py b/app/pkg/a.py\n+x\ndiff --git a/app/tests/test_a.py b/app/tests/test_a.py\n+y\ndiff --git a/app/tests/data.json b/app/tests/data.json\n+z\n")
        passing = TestList(present=frozenset(), passed=frozenset({"tests.test_a::one", "tests.test_a::two", "tests.test_other::one", "pkg.a::not_a_test"}))
        long_verdict = Verdict("fix", True, True, raw={"criteria": [{"status": "met", "criterion": "c" * 300}, {"status": "unmet", "criterion": "u"}, {"status": "met"}]})
        protected = what_to_protect(T, change, CheckResult(10, (), junit="standing"), long_verdict, Tests(lists={"standing": passing}))
        self.assertEqual(protected, {"criteria": ["c" * 200, ""], "tests": ["tests.test_a::one", "tests.test_a::two"]})
        now = TestList(present=frozenset({"tests.test_a::one", "tests.test_a::two"}), passed=frozenset({"tests.test_a::one"}))
        self.assertEqual(what_was_kept(protected, now), {"protected_tests": 2, "protected_criteria": 2, "still_passing": 1, "gone": [], "failing": ["tests.test_a::two"]})
        gone = TestList(present=frozenset({"tests.test_a::two"}), passed=frozenset({"tests.test_a::two"}))
        self.assertEqual(what_was_kept(protected, gone), {"protected_tests": 2, "protected_criteria": 2, "still_passing": 1, "gone": ["tests.test_a::one"], "failing": []})

    def test_the_guard_is_counted_from_the_check_of_the_work_that_held(self):
        lists = {"standing": TestList(passed=frozenset({"tests.test_a::one"})), FIRST: TestList(present=frozenset({"tests.test_a::one"}))}
        self.pod, self.tests = Pod(then=[FIRST]), Tests(lists=lists)
        change = Change(1, WAS.diff + "diff --git a/app/tests/test_a.py b/app/tests/test_a.py\n+t\n")
        tried = retry(a_job(T, PLAN, "r", self.pod, self.tests, Repo(), with_ci=False), change, CheckResult(10, (), junit="standing"), SENT_BACK)
        self.assertEqual(tried.guard, {"protected_tests": 1, "protected_criteria": 1, "still_passing": 0, "gone": [], "failing": ["tests.test_a::one"]})
