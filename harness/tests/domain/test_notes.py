"""The build notes: what is taken from a session's report, and what each role is shown."""
import unittest

from openfactory.domain.notes import VIEW_MAX_CHARS, decisions_of, notes_view


class TheDecisionsInAReport(unittest.TestCase):
    def test_the_bullets_under_the_last_decisions_line(self):
        report = "STATUS: done\nDECISIONS:\n- old one\n\nTESTS: pass\nDECISIONS:\n- kept the old name\n* used a dict\n\n- third, after a blank line\nBLOCKERS: none\n- not a decision"
        self.assertEqual(decisions_of(report), ["kept the old name", "used a dict", "third, after a blank line"])

    def test_a_decision_on_the_line_itself_and_text_before_the_first_bullet(self):
        self.assertEqual(decisions_of("DECISIONS: kept the old name\n- and used a dict"), ["kept the old name", "and used a dict"])
        self.assertEqual(decisions_of("DECISIONS:\nas follows\n- one"), ["one"], "a line before any bullet does not end the list")

    def test_none_and_no_such_line_are_no_decisions(self):
        self.assertEqual((decisions_of("DECISIONS: none"), decisions_of("DECISIONS: None.\n- x"), decisions_of("STATUS: done"), decisions_of(None)), ([], [], [], []))

    def test_at_most_five_each_cut_to_three_hundred_characters(self):
        found = decisions_of("**DECISIONS**: " + "h" * 400 + "\n" + "\n".join(f"- {n}" + "x" * 400 for n in range(8)))
        self.assertEqual((len(found), [len(x) for x in found], found[4][:1]), (5, [300] * 5, "3"))


class WhatEachRoleIsShown(unittest.TestCase):
    ENTRIES = [{"kind": "interface", "part": "a", "provides": ["money.total(amounts)"]},
               {"kind": "decisions", "role": "builder", "part": "b", "items": ["kept the old name"]},
               {"kind": "decisions", "role": "repair", "part": "", "items": []},
               {"kind": "finding", "key": "k1", "state": "open", "contract": "C1", "file": "a.py", "line": 3, "problem": "p" * 300},
               {"kind": "finding", "key": "k1", "state": "fixed", "contract": "C1", "file": "a.py", "line": 3, "problem": "adds one", "why": "test added"},
               {"kind": "protect", "criteria": ["an old one"], "tests": []},
               {"kind": "protect", "criteria": ["totals are sums"], "tests": ["tests.test_a::one", "tests.test_a::two", "tests.test_b::one"]}]

    def test_a_reviewer_sees_promises_and_decisions_and_no_findings(self):
        view = notes_view(self.ENTRIES, "review")
        self.assertIn("- part a: money.total(amounts)", view)
        self.assertIn("- builder b: kept the old name", view)
        self.assertNotIn("- repair", view, "a session that reported no decision is not listed")
        self.assertNotIn("Findings so far", view)
        self.assertNotIn("Keep these working", view)

    def test_a_repair_also_sees_each_finding_in_its_latest_state(self):
        view = notes_view(self.ENTRIES, "repair")
        self.assertIn("- [fixed] C1 a.py:3: adds one (test added)", view)
        self.assertNotIn("[open]", view, "the last entry for a finding is its state")
        self.assertNotIn("Keep these working", view)

    def test_a_retry_also_sees_what_to_keep_working_from_the_last_check_only(self):
        view = notes_view(self.ENTRIES, "retry")
        self.assertIn("- [fixed] C1 a.py:3: adds one (test added)", view)
        self.assertIn("- criterion met: totals are sums", view)
        self.assertIn("- tests.test_a: its 2 passing tests\n- tests.test_b: its 1 passing tests", view)
        self.assertNotIn("an old one", view)

    def test_a_findings_problem_is_cut_to_two_hundred_characters(self):
        view = notes_view(self.ENTRIES[3:4], "repair")
        self.assertIn("- [open] C1 a.py:3: " + "p" * 200 + "\n", view)

    def test_with_nothing_decided_there_is_no_decisions_heading(self):
        self.assertNotIn("Decisions the builders reported", notes_view(self.ENTRIES[2:3], "review"))
        self.assertNotIn("Decisions the builders reported", notes_view(self.ENTRIES[:1], "review"))

    def test_the_verifier_is_shown_nothing(self):
        with self.assertRaisesRegex(ValueError, "blind"):
            notes_view(self.ENTRIES, "verifier")

    def test_a_view_over_the_size_limit_is_cut_and_says_so(self):
        view = lambda n: notes_view([{"kind": "decisions", "role": "builder", "part": "", "items": ["x" * n]}], "review")
        n = VIEW_MAX_CHARS - (len(view(1)) - 1)
        self.assertEqual((VIEW_MAX_CHARS, len(view(n)), "cut at" in view(n)), (6000, 6000, False))
        cut = view(n + 1)
        self.assertTrue(cut.endswith("\n(cut at the view's size limit)\n"))
        self.assertEqual(len(cut), 6000 - 60 + len("\n(cut at the view's size limit)\n"))
