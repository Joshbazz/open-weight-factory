"""An investigation case as the spec writer's test."""
import unittest

from openfactory.domain.spec_cases import brief, case_from, spec_score

CASE = """---
id: a-case
kind: pre-ticket = a proposed ticket checked against what is already built
trigger: "A colleague, DM 2:41 PM: 'the load \\"failed\\"'"
source_agent: an-agent
question: Did it fail, or was it last week's file?
expected:
  - "Not a load failure: the same bytes as last week"
  - "The reply cannot name the earlier file"
must_not:           # wrong answers seen
  - "Call it a pipeline bug"
access:
  - "the-store read-only"
  - "the repo at 6f9edc6c"
access_gaps:
  - "Slack search found nothing"
time_budget_min: 30
measured_min: 20
status: answered
tickets: [T-1278, T-1300]
---

# The body: the answer in full. EXPECTED-BODY-TEXT
"""


class ACase(unittest.TestCase):
    def setUp(self):
        self.case = case_from("2026-11-12-a-case", CASE)

    def test_the_front_matter_is_read_as_the_shape_it_has(self):
        case = self.case
        self.assertEqual((case.id, case.kind, case.date, case.source_agent, case.time_budget_min, case.tickets),
                         ("a-case", "pre-ticket", "2026-11-12", "an-agent", 30, ("T-1278", "T-1300")))
        self.assertEqual(case.trigger, "A colleague, DM 2:41 PM: 'the load \"failed\"'")
        self.assertEqual(case.expected, ("Not a load failure: the same bytes as last week", "The reply cannot name the earlier file"))
        self.assertEqual((case.must_not, case.access), (("Call it a pipeline bug",), ("the-store read-only", "the repo at 6f9edc6c")))

    def test_a_case_with_no_kind_is_an_agents_miss_and_only_ticket_kinds_are_ticket_cases(self):
        bare = case_from("2026-11-09-x", "---\nid: x\nquestion: q\n---\n")
        self.assertEqual((bare.kind, bare.is_a_ticket_case, self.case.is_a_ticket_case), ("agent miss", False, True))
        self.assertTrue(case_from("2026-11-11-y", "---\nkind: agent-ticket\n---\n").is_a_ticket_case)

    def test_the_brief_is_the_trigger_and_the_question_and_never_the_answer(self):
        told = brief(self.case)
        self.assertIn("Did it fail, or was it last week's file?", told)
        self.assertIn("an-agent", told)
        for answer in ("Not a load failure", "pipeline bug", "EXPECTED-BODY-TEXT", "the-store read-only"):
            self.assertNotIn(answer, told)


class TheScore(unittest.TestCase):
    def setUp(self):
        self.case = case_from("2026-11-12-a-case", CASE)

    def test_it_counts_the_expected_facts_found_and_the_wrong_answers_given(self):
        told = spec_score(self.case, {"expected": [{"found": True}, {"found": False}], "must_not": [{"present": False}]})
        self.assertEqual(told, {"expected_total": 2, "expected_found": 1, "expected_share": 0.5, "must_not_total": 1,
                                "must_not_hit": 0, "clean": True})

    def test_a_mark_the_grader_left_out_is_a_miss_and_extra_marks_are_not_counted(self):
        short = spec_score(self.case, {"expected": [{"found": True}], "must_not": []})
        long = spec_score(self.case, {"expected": [{"found": True}] * 5, "must_not": [{"present": True}] * 3})
        self.assertEqual((short["expected_found"], short["must_not_hit"], long["expected_found"], long["must_not_hit"], long["clean"]),
                         (1, 0, 2, 1, False))


if __name__ == "__main__":
    unittest.main()
