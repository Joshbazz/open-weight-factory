"""The check on a ticket before a round is spent on it."""
import unittest

from openfactory.domain.preflight import preflight

GOOD = {"text": {"criteria": 6, "holdouts": 4, "files_named": 3},
        "reference": {"files": 4, "critical": 0, "critical_files": [], "apps": 1},
        "history": {"usually_with_missing": []},
        "plans": {"p1": {"files": 4, "file_recall": 1.0}}}


def flags(profile, plan=None):
    return {flag["flag"]: flag["level"] for flag in preflight(profile, plan)["flags"]}


class Preflight(unittest.TestCase):
    def test_a_ticket_with_nothing_to_flag_is_ready(self):
        checked = preflight(GOOD, "p1")
        self.assertEqual((checked["ready"], checked["flags"]), (True, []))
        self.assertEqual(checked["expects"], {"files": 4, "criteria": 6, "holdouts": 4, "plan": "p1"})

    def test_no_criteria_and_seven_files_are_warned_about(self):
        bad = {**GOOD, "text": {**GOOD["text"], "criteria": 0}, "reference": {**GOOD["reference"], "files": 9}}
        checked = preflight(bad)
        self.assertFalse(checked["ready"])
        self.assertEqual(flags(bad), {"no acceptance criteria counted": "warn", "9 files expected": "warn"})

    def test_the_plans_own_file_count_is_what_is_expected_when_a_plan_is_named(self):
        planned = {**GOOD, "plans": {"p1": {"files": 8, "file_recall": 0.625, "source_missed": ["a/gates.py", "a/loop.py"]}}}
        self.assertEqual(flags(planned, "p1"), {"8 files expected": "warn",
                                                "the plan gives no part 2 existing source file(s) the reference change edited": "warn"})
        renamed_tests_only = {**GOOD, "plans": {"p1": {"files": 4, "file_recall": 0.5, "source_missed": []}}}
        self.assertEqual(flags(renamed_tests_only, "p1"), {}, "a plan that only named its new tests differently is not warned about")
        self.assertEqual(flags(planned), {}, "with no plan named, the reference change's four files are what is expected")

    def test_a_plan_that_is_not_there_and_critical_files_are_warned_about(self):
        risky = {**GOOD, "reference": {**GOOD["reference"], "critical": 1, "critical_files": [".github/ci.yml"]}}
        told = flags(risky, "nope")
        self.assertEqual((told["no plan named nope"], told["touches 1 critical file(s)"]), ("warn", "warn"))

    def test_what_is_only_worth_knowing_is_a_note_and_does_not_stop_it_being_ready(self):
        noted = {"text": {"criteria": 12, "holdouts": 0, "files_named": 0}, "reference": {"files": 3, "apps": 2},
                 "history": {"usually_with_missing": ["a.py", "b.py"]}}
        checked = preflight(noted)
        self.assertTrue(checked["ready"])
        self.assertEqual(set(flags(noted).values()), {"note"})
        self.assertEqual(len(checked["flags"]), 5)

    def test_a_new_ticket_with_no_plan_and_no_reference_change_says_its_size_is_not_known(self):
        self.assertIn("no plan and no reference change", flags({"text": {"criteria": 3, "holdouts": 1, "files_named": 1}}))


if __name__ == "__main__":
    unittest.main()
