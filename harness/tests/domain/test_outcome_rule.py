"""The outcome rule: which verdict decides a round, and when a round is a PASS."""
import unittest

from openfactory.domain.records import Attempt, Change, CiResult, Verdict
from openfactory.domain.rules import decide


PASS = Verdict("pass", suite_ok=True, gates_ok=True)
FIX = Verdict("fix", suite_ok=True, gates_ok=True)
GREEN, RED = CiResult(True), CiResult(False)


def attempt(revision, verdict):
    return Attempt(Change(revision, "diff --git a/x.py b/x.py\n"), verdict=verdict)


class TheOutcomeRule(unittest.TestCase):
    def test_a_pass_with_green_ci_is_a_pass(self):
        self.assertTrue(decide([attempt(1, PASS)], GREEN, ci_required=True).passed)

    def test_a_pass_with_red_ci_is_a_fail(self):
        self.assertFalse(decide([attempt(1, PASS)], RED, ci_required=True).passed)

    def test_a_pass_with_no_ci_result_fails_when_ci_is_required(self):
        self.assertFalse(decide([attempt(1, PASS)], None, ci_required=True).passed)
        self.assertTrue(decide([attempt(1, PASS)], None, ci_required=False).passed)

    def test_the_verdict_after_the_retry_decides(self):
        o = decide([attempt(1, FIX), attempt(2, PASS)], GREEN, ci_required=True)
        self.assertTrue(o.passed)
        self.assertEqual(o.decided_by, 2)

    def test_a_second_retry_never_decides(self):
        o = decide([attempt(1, FIX), attempt(2, FIX), attempt(3, PASS)], GREEN, ci_required=True)
        self.assertFalse(o.passed)
        self.assertEqual(o.decided_by, 2)

    def test_a_pass_with_a_red_suite_is_a_fail(self):
        self.assertFalse(decide([attempt(1, Verdict("pass", suite_ok=False, gates_ok=True))], GREEN, True).passed)

    def test_the_labels_are_pass_and_fail(self):
        self.assertEqual(decide([attempt(1, PASS)], GREEN, True).label, "PASS: ready to merge")
        self.assertEqual(decide([attempt(1, FIX)], None, True).label, "FAIL: needs a person (draft PR)")
