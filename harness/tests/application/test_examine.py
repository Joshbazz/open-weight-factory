"""Examining a change that already exists: what may be asked for."""
import unittest

from openfactory.adapters.outbound.replay import MemoryNotes
from openfactory.application.examine import EXAMINE_SETTINGS, examine_change
from openfactory.application.job import Ports
from openfactory.application.replay import ReplayReport
from openfactory.domain.records import Change, Outcome, Ticket, Verdict
from openfactory.settings import RoundSettings
from tests.application.made_up import Judge, Pod, Repo, Store, Tests
from tests.support import P


class WhatMayBeAsked(unittest.TestCase):
    def test_what_may_be_asked(self):
        ticket = Ticket("T-1", "repo", "base", "text")
        for ask, why in ((["judge"], "ask for both"), (["reviewers"], "a plan is needed"), (["everyone"], "ask one or more of"), ([], "ask one or more of")):
            with self.subTest(ask=ask), self.assertRaisesRegex(ValueError, why):
                examine_change(ticket, None, "", Ports(None, None, None, None, None, None, P), "k", ask)

    def test_the_refusal_names_what_was_asked(self):
        ticket = Ticket("T-1", "repo", "base", "text")
        for ask, got in ((["check", "everyone", "anyone"], "got everyone, anyone"), ([], "got nothing")):
            with self.subTest(ask=ask), self.assertRaisesRegex(ValueError, got):
                examine_change(ticket, None, "", Ports(None, None, None, None, None, None, P), "k", ask)


class ExaminingWithMadeUpPorts(unittest.TestCase):
    DIFF = "diff --git a/a.py b/a.py\n+theirs\n"

    def test_a_control_is_checked_and_judged_once_with_no_ci_no_repair_and_no_retry(self):
        self.assertEqual(EXAMINE_SETTINGS, RoundSettings(review=False, ci_at_gate=False, ci_after_pass=False, ci_retry=False, max_retries=0))
        pod, tests, judge, store = Pod(), Tests(red={self.DIFF: ("t::a",)}), Judge(Verdict("fix", False, True)), Store()
        seen = examine_change(Ticket("T-1", "repo", "base", "text"), None, self.DIFF, Ports(pod, tests, judge, Repo(), store, MemoryNotes(), P), "k", ["check", "judge"])
        self.assertEqual((seen.change, seen.gate.before.new_failures, seen.gate.repaired, seen.reviewed, seen.verdict.answer), (Change(1, self.DIFF), ("t::a",), False, None, "fix"))
        self.assertEqual((pod.asked, tests.ci_asked, len(judge.asked)), ([], [], 1), "a red control is recorded as it is: nothing is sent to fix it")
        self.assertEqual([name for name, _, _ in store.saved], ["save_change", "save_gate", "save_verdict"])

    def test_the_check_alone(self):
        store = Store()
        seen = examine_change(Ticket("T-1", "repo", "base", "text"), None, self.DIFF, Ports(None, Tests(), None, Repo(), store, MemoryNotes(), P), "k", ["check"])
        self.assertEqual((seen.gate.before.green, seen.verdict, [name for name, _, _ in store.saved]), (True, None, ["save_change", "save_gate"]))


class AReplaysReport(unittest.TestCase):
    def test_the_same_means_the_same_ending_decided_by_the_same_revision(self):
        ended = lambda passed, by: Outcome(passed, by, None)
        self.assertTrue(ReplayReport(ended(True, 2), ended(True, 2)).same)
        self.assertFalse(ReplayReport(ended(True, 2), ended(True, 1)).same)
        self.assertFalse(ReplayReport(ended(True, 1), ended(False, 1)).same)
        self.assertFalse(ReplayReport(ended(True, 1), None).same, "a saved round that never reached an outcome is not the same as anything")
