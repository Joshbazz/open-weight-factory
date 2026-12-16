"""Use case: a ticket's profile, from its text, its reference change, its files' past and its plans."""
import unittest

from openfactory.application.profile_ticket import profile_ticket
from openfactory.domain.records import Ticket

DIFF = "diff --git a/apps/x/run.py b/apps/x/run.py\n@@ -1 +1,2 @@\n-a\n+b\n+c\ndiff --git a/apps/x/new.py b/apps/x/new.py\nnew file mode 100644\n@@ -0,0 +1 @@\n+n\n"


class Tickets:
    def __init__(self):
        self.kept = None

    def critical(self, repo):
        return ("apps/x/run.py",)

    def holdouts(self, ticket_id):
        return 4

    def factory_run(self, ticket_id):
        return {"merged": True, "verdict": "verified", "minutes": 27.7, "usd": 4.93}

    def plans(self, ticket_id):
        return {"p1": {"shards": [{"id": "a", "write_files": ["apps/x/run.py", "apps/x/other.py"]}]}}


class Workspace:
    def factory_diff(self, ticket):
        return DIFF


class History:
    def __init__(self):
        self.asked = None

    def history(self, ticket, files):
        self.asked = files
        return {file: {"commits": 3, "authors": ["p"], "fixes": 1, "days_since_last": 2.0, "lines_at_base": 10, "usually_with": []} for file in files}


class AProfile(unittest.TestCase):
    def test_a_ticket_with_a_reference_change_gets_all_five_parts(self):
        ticket = Ticket("T-1", "repo", "base", "**Acceptance Criteria:**\n1. one\n", app="apps/x", factory_head="head")
        history = History()
        made = profile_ticket(ticket, Tickets(), Workspace(), history)
        self.assertEqual((made["ticket"], made["base"], made["critical_patterns"]), ("T-1", "base", ["apps/x/run.py"]))
        self.assertEqual((made["text"]["criteria"], made["text"]["holdouts"]), (1, 4))
        self.assertEqual((made["factory"]["merged"], made["factory"]["minutes"]), (True, 27.7))
        self.assertRegex(made["text"]["sha"], r"^[0-9a-f]{16}$")
        self.assertEqual((made["reference"]["files"], made["reference"]["lines_changed"], made["reference"]["critical"]), (2, 4, 1))
        self.assertEqual(history.asked, ["apps/x/run.py"], "only files that existed at the base have a past to ask about")
        self.assertEqual(made["history"]["commits"], 3)
        self.assertEqual((made["plans"]["p1"]["file_recall"], made["plans"]["p1"]["file_precision"]), (0.5, 0.5))
        self.assertEqual((made["plans"]["p1"]["source_recall"], made["plans"]["p1"]["source_missed"]), (1.0, []),
                         "the new file is not held against the plan")

    def test_test_support_files_are_held_against_a_plan_and_test_modules_are_not(self):
        from openfactory.application.profile_ticket import is_test_support
        told = {path: is_test_support(path) for path in ("apps/x/tests/conftest.py", "apps/x/tests/snapshots/cli_help.txt",
                                                         "apps/x/tests/test_run.py", "apps/x/run.py", "conftest.py")}
        self.assertEqual(list(told.values()), [True, True, False, False, True])

    def test_a_ticket_with_no_reference_change_is_profiled_from_its_text_and_plans_alone(self):
        made = profile_ticket(Ticket("T-2", "repo", "base", "text"), Tickets(), None, None)
        self.assertEqual((made["reference"], made["history"]), (None, None))
        self.assertEqual(made["plans"]["p1"]["files"], 2)
        self.assertNotIn("file_recall", made["plans"]["p1"])


if __name__ == "__main__":
    unittest.main()
