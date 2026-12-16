"""The check a change must pass: the suite, the ticket's own check, CI, in that order."""
import unittest

from openfactory.application.check import check, failure_text, make_green
from openfactory.domain.records import Change, CheckResult, CiRun, OwnCheck, Plan, PlanPart, SuiteRun, Ticket
from tests.application.made_up import Pod, Repo, Tests as Fakes
from tests.support import P, a_job


class WhatACheckRuns(unittest.TestCase):
    """check(), with a made-up checker that counts what it is asked."""

    class Tests:
        def __init__(self, suite, own=None, ci=CiRun(True, {})):
            self.answers, self.ci_calls = (suite, own, ci), 0

        def suite(self, ticket, change):
            return self.answers[0]

        def own_check(self, ticket, change):
            return self.answers[1]

        def ci(self, ticket, change):
            self.ci_calls += 1
            return self.answers[2]

    T, C = Ticket("T-1", "repo", "base", "text"), Change(1, "diff --git a/x.py b/x.py\n")

    def test_a_red_suite_never_reaches_ci(self):
        tests = self.Tests(SuiteRun(10, ("tests/test_x.py::test_y",)))
        self.assertFalse(check(self.T, self.C, tests).green)
        self.assertEqual(tests.ci_calls, 0)

    def test_a_green_suite_with_red_ci_is_red_and_carries_the_ci_log(self):
        tests = self.Tests(SuiteRun(10, ()), ci=CiRun(False, {"pytest": "failure"}, ("[CI pytest] tests/test_x.py::test_y",), "the log"))
        result = check(self.T, self.C, tests)
        self.assertEqual((result.green, result.new_failures, result.ci_log), (False, ("[CI pytest] tests/test_x.py::test_y",), "the log"))

    def test_the_tickets_own_check_can_fail_a_green_suite_and_skips_ci(self):
        tests = self.Tests(SuiteRun(10, ()), own=OwnCheck("t_1", ("tests/test_x.py::test_z",)))
        self.assertFalse(check(self.T, self.C, tests).green)
        self.assertEqual(tests.ci_calls, 0)

    def test_a_test_the_suite_named_is_not_named_twice(self):
        tests = self.Tests(SuiteRun(10, ("t::a",)), own=OwnCheck("k", ("t::a", "t::b")))
        self.assertEqual(check(self.T, self.C, tests).own_check.failures, ("t::b",))


class WhatARepairIsTold(unittest.TestCase):
    """failure_text(): how much of a long list is shown, and when the misfits go with it."""

    def text(self, failures=(), misfits=(), **more):
        return failure_text(Ticket("T-1", "repo", "base", "text", suite="unit"), CheckResult(10, tuple(failures), **more), list(misfits), P)

    def test_forty_failures_are_named_and_the_rest_counted(self):
        names = [f"t::{n:02}" for n in range(45)]
        self.assertEqual(self.text(names[:40]).splitlines()[-1], "  t::39")
        self.assertEqual(self.text(names[:41]).splitlines()[-2:], ["  t::39", "  and 1 more"])
        self.assertEqual(self.text(names).splitlines()[-1], "  and 5 more")

    def test_up_to_eight_misfits_go_with_the_failures_and_a_longer_list_is_left_out(self):
        misfits = [f"misfit {n}" for n in range(9)]
        self.assertIn("  misfit 7", self.text(["t::a"], misfits[:8]))
        self.assertNotIn("misfit", self.text(["t::a"], misfits), "a list that long says the fit check is wrong, not the change")

    def test_a_suite_that_did_not_finish_and_a_ci_log_are_said(self):
        self.assertEqual(self.text(crashed=True), "  (the suite did not finish: see the log)")
        self.assertIn("the end of the CI log", self.text(["[CI pytest] t::a"], ci_log="the end of the CI log"))
        own = self.text(own_check=OwnCheck("t_1", ("t::z",)))
        self.assertIn('run-tests repo unit -- tests -k "t_1"', own)
        self.assertNotIn("did not finish", own)


class MakingAChangeGreen(unittest.TestCase):
    T, PLAN = Ticket("T-1", "repo", "base", "text"), Plan((PlanPart("a", "one", ("a.py",)),))
    WAS = Change(1, "diff --git a/a.py b/a.py\n+built\n")
    REPAIRED = WAS.diff + "+repaired\n"

    def test_a_green_change_starts_no_repair(self):
        pod, tests = Pod(), Fakes()
        gate = make_green(a_job(self.T, self.PLAN, "r", pod, tests, Repo(), with_ci=False), self.WAS)
        self.assertEqual((gate.repaired, gate.result.green, gate.result.repaired, pod.asked), (False, True, False, []))

    def test_a_red_change_gets_one_repair_and_the_check_after_it_says_it_is_a_repairs(self):
        pod, tests = Pod(then=[self.REPAIRED]), Fakes(red={self.WAS.diff: ("t::a",)})
        gate = make_green(a_job(self.T, self.PLAN, "r", pod, tests, Repo(), with_ci=False), self.WAS, "repairb", ["misfit one"])
        self.assertEqual((gate.change, gate.repaired, gate.before.repaired, gate.after.repaired, gate.result.green), (Change(1, self.REPAIRED), True, False, True, True))
        self.assertEqual((pod.asked[0].id, pod.asked[0].role, pod.asked[0].start_diff, gate.misfits), ("r-repairb", "repair", self.WAS.diff, ("misfit one",)))
        self.assertIn("  t::a", pod.asked[0].instructions)
        self.assertIn("  misfit one", pod.asked[0].instructions)

    def test_a_repair_that_changes_nothing_leaves_the_change_as_it_was_and_still_red(self):
        pod, tests = Pod(then=[""]), Fakes(red={self.WAS.diff: ("t::a",)})
        gate = make_green(a_job(self.T, self.PLAN, "r", pod, tests, Repo(), with_ci=False), self.WAS)
        self.assertEqual((gate.change, gate.result.green, gate.result.repaired, len(tests.suites)), (self.WAS, False, True, 2))
