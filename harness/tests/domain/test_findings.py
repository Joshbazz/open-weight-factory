"""A reviewer's findings: which are kept, which are dropped and why, and how two reviewers' findings are merged."""
import unittest

from openfactory.domain import findings as F


class FindingsAreCheckedBeforeTheyAreBelieved(unittest.TestCase):
    """validate() and merge(), with made-up findings."""

    FILE = "def total(xs):\n    return sum(xs) + 1\n"
    TICKET = "The total is the sum of the amounts and nothing else."
    GOOD = {"severity": "blocker", "file": "repo/app.py", "line": 2, "code": "return sum(xs) + 1",
            "ticket": "the sum of the amounts and nothing else", "problem": "adds one", "scenario": "total([1, 2]) gives 4, the ticket says 3"}

    def checked(self, *raw):
        return F.validate(list(raw), "repo", ("app.py",), lambda path: self.FILE if path == "app.py" else None, self.TICKET)

    def test_a_finding_with_real_quotes_is_kept(self):
        kept, dropped = self.checked(self.GOOD)
        self.assertEqual((len(kept), dropped, kept[0].file), (1, [], "app.py"))

    def test_an_invented_code_line_or_ticket_sentence_is_dropped_with_the_reason(self):
        _, dropped = self.checked(dict(self.GOOD, code="return sum(xs) + 2"), dict(self.GOOD, ticket="the total must be rounded up"),
                                  dict(self.GOOD, file="repo/other.py"), dict(self.GOOD, scenario="it breaks"), dict(self.GOOD, severity="note"))
        self.assertEqual([d["why"] for d in dropped], [
            "the code quote is not a line of the file as it stands", "the ticket quote is not in the ticket",
            "the file is not part of the change", "no concrete scenario", "no severity of blocker or should_fix"])

    def test_a_reviewer_is_held_to_five(self):
        kept, dropped = self.checked(*[self.GOOD] * 7)
        self.assertEqual((len(kept), [d["why"] for d in dropped]), (5, ["over the limit of 5"] * 2))

    def test_two_reviewers_on_one_defect_make_one_finding(self):
        one, _ = self.checked(self.GOOD)
        merged, duplicates = F.merge({"a": one, "b": one})
        self.assertEqual((len(merged), merged[0].part, merged[0].also[0]["lens"], duplicates[0]["same_as"]), (1, "a", "b", "a#1"))

    def test_one_reviewer_twice_in_one_file_stays_two(self):
        two, _ = self.checked(self.GOOD, self.GOOD)
        self.assertEqual([f.n for f in F.merge({"a": two})[0]], [1, 2])


class TheEdgesOfTheRule(unittest.TestCase):
    """How short a quote may be, how many findings are read, and what makes two findings one."""

    FILE = "def total(xs):\n    return sum(xs) + 1\n"
    TICKET = "The total is the sum of the amounts and nothing else."
    GOOD = {"severity": "blocker", "file": "repo/app.py", "line": 2, "code": "return sum(xs) + 1",
            "ticket": "the sum of the amounts and nothing else", "problem": "adds one", "scenario": "total([1, 2]) gives 4, the ticket says 3"}

    def why(self, **changed):
        kept, dropped = F.validate([dict(self.GOOD, **changed)], "repo", ("app.py",), lambda path: self.FILE if path == "app.py" else None, self.TICKET)
        return dropped[0]["why"] if dropped else None

    def test_a_code_quote_must_be_eight_characters_once_spacing_is_flattened(self):
        self.assertIsNone(self.why(code="total(xs"))
        self.assertEqual(self.why(code="otal(xs"), "the code quote is not a line of the file as it stands")
        self.assertIsNone(self.why(code="return   `sum(xs)`\n + 1"), "spacing and markdown marks do not count against a quote")

    def test_a_ticket_quote_must_be_twelve_characters(self):
        self.assertIsNone(self.why(ticket="the total is"))
        self.assertEqual(self.why(ticket="he total is"), "the ticket quote is not in the ticket")

    def test_a_scenario_must_be_twenty_characters(self):
        self.assertIsNone(self.why(scenario="x" * 20))
        self.assertEqual(self.why(scenario="x" * 19), "no concrete scenario")

    def test_a_file_in_the_change_that_cannot_be_read_is_said_so(self):
        _, dropped = F.validate([self.GOOD], "repo", ("app.py",), lambda path: None, self.TICKET)
        self.assertEqual(dropped[0]["why"], "the file does not exist")

    def test_only_the_first_ten_are_read_and_a_dropped_ones_problem_is_cut_short(self):
        raw = [dict(self.GOOD, problem="p" * 500)] * 12
        kept, dropped = F.validate(raw, "repo", ("app.py",), lambda path: self.FILE, self.TICKET)
        self.assertEqual((len(kept), [d["n"] for d in dropped], {len(d["problem"]) for d in dropped}), (5, [6, 7, 8, 9, 10], {200}))
        self.assertEqual([k.n for k in kept], [1, 2, 3, 4, 5])

    def test_two_reviewers_in_one_file_on_different_contract_items_stay_two(self):
        validate = lambda **more: F.validate([dict(self.GOOD, **more)], "repo", ("app.py",), lambda path: self.FILE, self.TICKET)[0]
        merged, duplicates = F.merge({"a": validate(contract="C1"), "b": validate(contract="C2")})
        self.assertEqual(([f.contract for f in merged], duplicates), (["C1", "C2"], []))
        merged, duplicates = F.merge({"a": validate(contract="C1"), "b": validate(contract=" c1 ")})
        self.assertEqual((len(merged), len(duplicates)), (1, 1), "the same item, however it was typed")


class ReadingAReviewersAnswer(unittest.TestCase):
    def test_the_last_object_with_the_key_is_the_answer(self):
        self.assertEqual(F.last_json('first {"findings": [1]} then {"findings": [{"n": 2}]} done', "findings"), {"findings": [{"n": 2}]})
        self.assertEqual(F.last_json('```json\n{"findings": []}\n```', "findings"), {"findings": []})
        self.assertEqual(F.last_json('{"other": 1} and {"findings": [3]}and {"other": 2}', "findings"), {"findings": [3]})

    def test_nothing_readable_is_none(self):
        for text in ("", None, "no json here", '{"findings": [', '{"other": 1}', '["findings"]'):
            self.assertIsNone(F.last_json(text, "findings"))
