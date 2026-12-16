"""The judge stage: what reaches the judge and what does not."""
import unittest

from openfactory.adapters.outbound.run_folder import score_json
from openfactory.application.judge import judge
from openfactory.domain.records import Change, CheckResult, Ticket, Verdict
from tests.support import a_job


class AChangeStillRedIsNotJudged(unittest.TestCase):
    def test_no_judge_is_asked_and_the_verdict_says_what_is_red(self):
        class Never:
            def judge(self, case):
                raise AssertionError("a red change reached the judge")

        red = CheckResult(10, ("t::b", "t::a"), repaired=True)
        verdict = judge(a_job(Ticket("T-1", "repo", "base", "text"), None, "r", judge=Never()), Change(1, "diff"), red, "report")
        self.assertEqual((verdict.answer, verdict.incomplete, verdict.passed), ("incomplete", ("t::a", "t::b"), False))
        self.assertEqual((verdict.suite_ok, verdict.gates_ok), (False, False))
        self.assertEqual(score_json(verdict)["incomplete"], ["t::a", "t::b"])

    def test_a_change_that_was_never_repaired_goes_to_the_judge_as_it_is(self):
        class Yes:
            def judge(self, case):
                return Verdict("pass", True, True)

        self.assertTrue(judge(a_job(Ticket("T-1", "repo", "base", "text"), None, "r", judge=Yes()), Change(1, "diff"), CheckResult(10, ()), "report").passed)

    def test_an_answer_that_is_not_one_of_the_four_is_no_answer_whoever_the_judge_is(self):
        class Chatty:
            def judge(self, case):
                return Verdict("looks good to me", True, True)

        verdict = judge(a_job(Ticket("T-1", "repo", "base", "text"), None, "r", judge=Chatty()), Change(1, "diff"), CheckResult(10, ()), "report")
        self.assertEqual((verdict.answer, verdict.passed), (None, False))

    def test_a_red_change_that_no_repair_was_tried_on_goes_to_the_judge_too(self):
        """Only a change still red after its repair is kept back. A retry is checked with no repair, and judged as it is."""
        class Yes:
            asked = 0

            def judge(self, case):
                Yes.asked += 1
                return Verdict("fix", False, True)

        verdict = judge(a_job(Ticket("T-1", "repo", "base", "text"), None, "r", judge=Yes()), Change(1, "diff"), CheckResult(10, ("t::a",)), "report")
        self.assertEqual((verdict.answer, Yes.asked), ("fix", 1))

    def test_a_suite_that_did_not_finish_after_a_repair_is_said_so(self):
        crashed = CheckResult(0, (), crashed=True, repaired=True)
        verdict = judge(a_job(Ticket("T-1", "repo", "base", "text"), None, "r", judge=None), Change(1, "diff"), crashed, "report")
        self.assertEqual(verdict.incomplete, ("(the suite did not finish)",))
