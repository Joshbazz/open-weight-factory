"""The few questions a record answers about itself. Stages branch on these, so each has its edges written out."""
import unittest

from openfactory.domain.records import Change, CheckResult, FixResult, OwnCheck, RetryResult, ReviewFinding, SessionResult, Verdict


def session(**fields):
    return SessionResult(**{"id": "r-a", "exit_code": 0, "reason": "completed", "seconds": 60, "diff": "diff --git a/a.py b/a.py\n", **fields})


class WhatASessionSaysOfItself(unittest.TestCase):
    def test_completed_needs_a_clean_exit_and_the_word_completed(self):
        self.assertTrue(session().completed)
        self.assertFalse(session(exit_code=1).completed, "it said completed and exited with an error")
        self.assertFalse(session(reason="stopped").completed, "it exited cleanly and was stopped")
        self.assertFalse(session(exit_code=1, reason="stopped").completed)

    def test_ended_early_is_any_ending_but_finishing_or_running_out_of_time(self):
        self.assertTrue(session(reason="server lost").ended_early)
        self.assertFalse(session().ended_early, "it finished")
        self.assertFalse(session(reason=None).ended_early, "no reason recorded is not an early end")
        self.assertFalse(session(reason="timeout", timed_out=True).ended_early, "running out of time is its own case")
        self.assertFalse(session(timed_out=True).ended_early)

    def test_stopped_empty_is_stopped_by_the_harness_with_nothing_written(self):
        self.assertTrue(session(stopped_reason="no edit in 20 minutes", diff="").stopped_empty)
        self.assertTrue(session(stopped_reason="no edit in 20 minutes", diff="  \n").stopped_empty)
        self.assertFalse(session(stopped_reason="no edit in 20 minutes").stopped_empty, "stopped, but it had written something")
        self.assertFalse(session(diff="").stopped_empty, "nothing written, but nobody stopped it")

    def test_what_a_session_is_assumed_to_be_until_told_otherwise(self):
        plain = session()
        self.assertEqual((plain.timed_out, plain.stopped_reason, plain.report, plain.review_file), (False, None, "", ""))


class WhatAChangeAndACheckSayOfThemselves(unittest.TestCase):
    def test_a_change_names_its_files_and_knows_when_it_is_empty(self):
        change = Change(1, "diff --git a/app/a.py b/app/a.py\n+x\ndiff --git a/b.py b/b.py\n+y\n")
        self.assertEqual((change.files, change.empty, Change(1, " \n").empty), (("app/a.py", "b.py"), False, True))

    def test_a_check_is_green_only_with_no_failure_of_any_kind(self):
        self.assertTrue(CheckResult(10, ()).green)
        self.assertFalse(CheckResult(10, ("t::a",)).green)
        self.assertFalse(CheckResult(0, (), crashed=True).green)
        self.assertFalse(CheckResult(10, (), own_check=OwnCheck("k", ("t::a",))).green)
        self.assertTrue(CheckResult(10, (), own_check=OwnCheck("k", ())).green)
        self.assertFalse(CheckResult(10, ()).repaired, "a check is not a repair's check unless it says so")


class WhatARecordIsUntilToldOtherwise(unittest.TestCase):
    """Defaults are read as facts by the summary and the trace, so each is written down."""

    def test_the_counts_start_at_nought_and_nothing_is_changed_or_carried(self):
        verdict = Verdict("pass", True, True)
        self.assertEqual((verdict.holdouts_passed, verdict.holdouts_failed, verdict.holdouts_total, verdict.usd, verdict.carried_over, verdict.findings),
                         (0, 0, 0, 0.0, "", ()))
        retried = RetryResult(Change(2, ""), ())
        self.assertEqual((retried.findings_sent, retried.carried_over, retried.gate, retried.guard), (0, "", None, {}))
        self.assertEqual(FixResult(Change(1, ""), sent=0).changed, False)
        finding = ReviewFinding(1, "blocker", "a.py", 3, "code", "ticket", "problem", "scenario")
        self.assertEqual((finding.part, finding.part_n, finding.also), ("", 0, ()))
