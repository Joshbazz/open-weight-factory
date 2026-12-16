"""Planning a ticket: the size and overlap rules, with made-up plans and a made-up planner."""
import unittest

from openfactory.application.plan_ticket import line_count, plan_ticket
from openfactory.domain.records import PlanDraft, Ticket


class PlanningATicket(unittest.TestCase):
    """The plan use case: its rules with made-up plans, and the four saved planner runs that used today's prompt."""

    T = Ticket("T-1", "repo", "base", "the ticket")

    class Repo:
        LINES = {"app/big.py": 900, "app/huge.py": 1200, "app/small.py": 40}

        def read_at_base(self, ticket, path):
            return "x\n" * self.LINES[path] if path in self.LINES else None

    def planner(self, *plans):
        asked = []

        class Fake:
            def plan(self, ticket, note="", attempt=1):
                asked.append(note)
                return PlanDraft({"shards": plans[attempt - 1]}, {"usd": 1.0, "is_error": False, "num_turns": 9, "duration_s": 60})

        return Fake(), asked

    def part(self, pid, *files):
        return {"id": pid, "write_files": list(files), "read_files": [], "where": [f"{f.split('/')[-1]}: in run()" for f in files]}

    def test_a_plan_with_small_parts_is_kept_as_it_is(self):
        planner, asked = self.planner([self.part("a", "repo/app/big.py", "app/tests/test_big.py"), self.part("b", "app/new.py")])
        planned = plan_ticket(self.T, planner, self.Repo())
        self.assertEqual((planned.usable, planned.refused_first, asked), (True, None, [""]))
        self.assertEqual(planned.plan["shards"][0]["write_files"], ["app/big.py", "app/tests/test_big.py"], "file names are made relative to the repo")
        self.assertEqual(planned.check["source_files_per_part"], {"a": 1, "b": 1})

    def test_a_part_with_two_long_files_is_refused_and_planned_once_more(self):
        planner, asked = self.planner([self.part("a", "app/big.py", "app/huge.py")], [self.part("a", "app/big.py"), self.part("b", "app/huge.py")])
        planned = plan_ticket(self.T, planner, self.Repo())
        self.assertEqual(planned.refused_first["too_big"], ["part a changes 2 source files (big.py: 900 lines, huge.py: 1200 lines); the limit is two, with at most one over 800 lines"])
        self.assertIn("Your first plan was refused", asked[1])
        self.assertIn("- part a changes 2 source files", asked[1])
        self.assertTrue(planned.usable)

    def test_three_source_files_in_one_part_is_too_big_and_a_new_file_counts(self):
        planner, _ = self.planner([self.part("a", "app/small.py", "app/new1.py", "app/new2.py")], [self.part("a", "app/small.py", "app/new1.py", "app/new2.py")])
        planned = plan_ticket(self.T, planner, self.Repo())
        self.assertFalse(planned.usable)
        self.assertIn("small.py: 40 lines, new1.py: new, new2.py: new", planned.check["too_big"][0])

    def test_two_parts_owning_one_file_is_not_usable(self):
        planner, _ = self.planner([self.part("a", "app/small.py"), self.part("b", "app/small.py")])
        planned = plan_ticket(self.T, planner, self.Repo())
        self.assertEqual((planned.usable, planned.check["file_overlap"]), (False, ["app/small.py: a and b"]))

    def test_a_ticket_carrying_holdout_text_never_reaches_the_planner(self):
        planner, asked = self.planner([])
        with self.assertRaisesRegex(ValueError, "holdout"):
            plan_ticket(Ticket("T-1", "repo", "base", "HOLDOUT CHECKS (verifier only)"), planner, self.Repo())
        self.assertEqual(asked, [])


class CountingAFilesLines(unittest.TestCase):
    def test_a_last_line_with_no_newline_still_counts_and_a_missing_file_has_none(self):
        self.assertEqual([line_count(text) for text in (None, "", "a", "a\n", "a\nb", "a\nb\n")], [0, 0, 1, 1, 2, 2])
