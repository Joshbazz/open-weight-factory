"""Use case: a spec writer answers a case, and its ticket is marked against the case's answer."""
import unittest

from openfactory.application.write_spec import write_spec
from openfactory.domain.spec_cases import SpecCase, SpecDraft

CASE = SpecCase("2026-11-12-a-case", "a-case", "pre-ticket", "a trigger", "a question", expected=("f1", "f2"), must_not=("w1",))
TICKET = "# T\n**Acceptance Criteria:**\n1. one\n2. two\n"


class Cases:
    def commit_before(self, case):
        return "abc123"


class Writer:
    def __init__(self, ticket=TICKET):
        self.ticket, self.saw = ticket, None

    def write(self, case, commit):
        self.saw = (case.folder, commit)
        return SpecDraft(ticket_md=self.ticket, facts=({"fact": "f1", "evidence": "a.py"},), not_read=("the database",))


class Grader:
    def __init__(self):
        self.asked = 0

    def grade(self, case, draft):
        self.asked += 1
        return {"expected": [{"found": True}, {"found": False}], "must_not": [{"present": False}]}


class WritingASpec(unittest.TestCase):
    def test_the_writer_reads_the_repo_as_it_stood_before_the_case_and_its_ticket_is_marked(self):
        writer, grader = Writer(), Grader()
        written = write_spec(CASE, Cases(), writer, grader)
        self.assertEqual(writer.saw, ("2026-11-12-a-case", "abc123"))
        self.assertEqual((written.score["expected_found"], written.score["expected_total"], written.score["clean"]), (1, 2, True))
        self.assertEqual((written.text["criteria"], written.commit), (2, "abc123"))

    def test_the_tickets_own_text_is_checked_whatever_the_marks(self):
        written = write_spec(CASE, Cases(), Writer("# A ticket with no criteria\n"), Grader())
        self.assertIn("no acceptance criteria counted", [flag["flag"] for flag in written.flags])

    def test_no_grader_or_no_ticket_means_no_score_and_nothing_is_asked(self):
        self.assertIsNone(write_spec(CASE, Cases(), Writer(), None).score)
        grader = Grader()
        self.assertIsNone(write_spec(CASE, Cases(), Writer(""), grader).score)
        self.assertEqual(grader.asked, 0)


if __name__ == "__main__":
    unittest.main()
