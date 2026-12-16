"""Several judges on one change: the change passes when most of them pass it."""
import unittest

from openfactory.domain.judging import findings_by_file, most_pass, panel_verdict, readable
from openfactory.domain.records import Finding, Verdict

PASS = Verdict("pass", True, True, summary="fine", usd=1.0, seconds=60.0, measures={"grade_id": "aa"})
FIX = Verdict("fix", True, True, findings=(Finding("blocker", "a.py:3", "wrong sum"),), summary="no", usd=0.5,
              seconds=30.0, measures={"grade_id": "bb"})


class MostPass(unittest.TestCase):
    def test_more_than_half_is_most_and_half_is_not(self):
        for verdicts, most in (([PASS], True), ([FIX], False),
                               ([PASS, FIX], False), ([PASS, PASS], True),
                               ([PASS, PASS, FIX], True), ([PASS, FIX, FIX], False),
                               ([PASS, PASS, FIX, FIX], False), ([PASS, PASS, PASS, FIX], True)):
            with self.subTest(answers=[v.answer for v in verdicts]):
                self.assertEqual(most_pass(verdicts), most)

    def test_a_pass_the_gates_or_the_suite_deny_is_not_a_pass(self):
        gated = Verdict("pass", True, False)
        self.assertFalse(most_pass([PASS, gated, FIX]))

    def test_a_judge_that_could_not_be_read_counts_against(self):
        self.assertFalse(most_pass([PASS, Verdict(None, True, True)]))


class ThePanelsVerdict(unittest.TestCase):
    def test_one_judge_is_a_panel_of_one_and_its_verdict_is_untouched(self):
        self.assertIs(panel_verdict([FIX]), FIX)

    def test_no_judges_is_refused(self):
        with self.assertRaisesRegex(ValueError, "at least one judge"):
            panel_verdict([])

    def test_two_of_three_pass_so_it_passes_and_the_outvoted_blocker_is_only_in_the_record(self):
        verdict = panel_verdict([FIX, PASS, PASS])
        self.assertEqual((verdict.passed, verdict.answer, verdict.summary, verdict.findings), (True, "pass", "fine", ()))
        self.assertEqual((verdict.usd, verdict.seconds), (2.5, 150.0))
        self.assertEqual((verdict.measures["panel_rule"], verdict.measures["panel_passes"], verdict.measures["grade_id"]), ("most", 2, "aa"))
        self.assertEqual(verdict.measures["panel"][0],
                         {"seat": 1, "answer": "fix", "passed": False, "summary": "no", "findings": [["blocker", "a.py:3", "wrong sum"]],
                          "usd": 0.5, "seconds": 30.0, "grade_id": "bb"})
        self.assertEqual([seat["seat"] for seat in verdict.measures["panel"]], [1, 2, 3])

    def test_two_of_three_fail_so_it_fails_with_one_finding_per_file(self):
        other = Verdict("fix", True, True, findings=(Finding("blocker", "a.py:3", "the sum is off"), Finding("should_fix", "b.py:9", "no test")))
        verdict = panel_verdict([PASS, FIX, other])
        self.assertEqual((verdict.passed, verdict.answer, verdict.summary), (False, "fix", "no"))
        self.assertEqual([(f.where, f.detail) for f in verdict.findings], [("a.py:3", "wrong sum"), ("b.py:9", "no test")])

    def test_two_judges_who_disagree_do_not_pass_it(self):
        self.assertFalse(panel_verdict([PASS, FIX]).passed)
        self.assertFalse(panel_verdict([FIX, PASS]).passed)


class OneFindingPerFile(unittest.TestCase):
    """The shape of the first run that showed the need: three judges, the same two defects in one file, each in
    words of its own, and one judge grading the first a step lower (T-1322 K-panel3-d3)."""
    ONE = Verdict("fix", True, True, findings=(Finding("blocker", "runner.py run_gates (flaky = sorted(...))", "missing counts as passed"),
                                              Finding("should_fix", "runner.py (`from . import gates as part_a_gates`)", "scaffolding left in")))
    TWO = Verdict("fix", True, True, findings=(Finding("blocker", "runner.py run_gates (`flaky = sorted(set(`)", "an absent id is treated as passed"),
                                              Finding("should_fix", "runner.py:14", "leftover from building in parts")))
    THREE = Verdict("fix", True, True, findings=(Finding("should_fix", "runner.py _rerun_new_failures", "marked flaky when never run"),
                                                Finding("should_fix", "runner.py (run_gates)", "still carries scaffolding")))

    def test_three_wordings_of_two_defects_in_one_file_are_one_finding_in_the_first_judges_words(self):
        (found,) = findings_by_file([self.ONE, self.TWO, self.THREE])
        self.assertEqual((found.severity, found.where), ("blocker", "runner.py"))
        self.assertEqual(found.detail, "runner.py run_gates (flaky = sorted(...)): missing counts as passed\n\n"
                                       "runner.py (`from . import gates as part_a_gates`): scaffolding left in")

    def test_the_gravest_grading_of_a_file_wins_whichever_seat_gave_it(self):
        (found,) = findings_by_file([self.THREE, self.TWO])
        self.assertEqual((found.severity, found.detail.split(":")[0]), ("blocker", "runner.py run_gates (`flaky = sorted(set(`)"))

    def test_each_file_is_its_own_finding_in_the_order_first_raised_and_a_lone_finding_is_untouched(self):
        note = Finding("note", "tests/test_x.py:91 (the fixture)", "odd name")
        found = findings_by_file([Verdict("fix", True, True, findings=(note,)), self.TWO])
        self.assertEqual([f.where for f in found], ["tests/test_x.py:91 (the fixture)", "runner.py"])
        self.assertIs(found[0], note)

    def test_a_severity_nobody_defined_ranks_below_a_note(self):
        odd = Verdict("fix", True, True, findings=(Finding("nit", "a.py", "x"),))
        self.assertEqual(findings_by_file([odd, Verdict("fix", True, True, findings=(Finding("note", "a.py:2", "y"),))])[0].severity, "note")

    def test_no_findings_is_no_findings(self):
        self.assertEqual(findings_by_file([PASS, PASS]), ())


class AnAnswerThatIsNotOneOfTheFour(unittest.TestCase):
    def test_it_is_no_answer(self):
        self.assertIsNone(readable(Verdict("LGTM", True, True)).answer)
        self.assertIsNone(readable(Verdict(None, True, True)).answer)

    def test_the_four_are_left_alone(self):
        for answer in ("pass", "fix", "incomplete", "no_change"):
            verdict = Verdict(answer, True, True)
            self.assertIs(readable(verdict), verdict)


if __name__ == "__main__":
    unittest.main()
