"""The small pure pieces that turn records into figures: a run's summary row, a span's facts, a plan's size rule."""
import unittest

from openfactory.domain import planning
from openfactory.domain.records import Change, FixResult, Outcome, RetryResult, Ticket, Verdict
from openfactory.domain.summary import summary_row
from openfactory.domain.trace_facts import facts


class ARunsSummaryRow(unittest.TestCase):
    META = {"ticket": "T-1", "arm": "D", "rep": 2, "build_s": 600, "gate": {"repaired": False},
            "assemble": {"parts": {"a": {"out_of_scope": ["x.py"]}, "b": {"out_of_scope": []}}}, "validity": {"valid": True, "compactions": 0}}
    SESSIONS = [{"model": "qwen", "wall_s": 100.4, "tokens": {"output_tokens": 1500}, "peak_context_tokens": 40000,
                 "tools": {"bash: run-tests repo unit": {"seconds": 30.2}, "bash: grep": {"seconds": 5}}},
                {"model": "qwen", "wall_s": 50.3, "tokens": {"output_tokens": 500}, "peak_context_tokens": 90000, "tools": {"bash: cd x && run-tests": {"seconds": 10.1}}},
                {"model": "claude-opus", "wall_s": 999, "tokens": {"output_tokens": 99999}, "peak_context_tokens": 999999, "tools": {"run-tests": {"seconds": 999}}}]

    def test_only_the_builders_sessions_are_counted_and_only_test_runs_as_test_time(self):
        row = summary_row(self.META, {"sessions": self.SESSIONS}, {"verdict": "fix", "verifier_usd": 0.5}, {"verdict": "pass", "verifier_usd": 0.25, "suite_ok": True,
                          "holdouts": {"passed": 3, "count": 4}}, "qwen")
        self.assertEqual({k: row[k] for k in ("run", "parts", "slot-s", "Qwen out tok", "peak ctx", "test s", "gate", "verdict", "holdouts", "suite", "out of scope", "verifier $")},
                         {"run": "D-2", "parts": 2, "slot-s": 151, "Qwen out tok": "2,000", "peak ctx": "90,000", "test s": 40, "gate": "green", "verdict": "fix→pass",
                          "holdouts": "3/4", "suite": True, "out of scope": 1, "verifier $": "$0.75"})

    def test_a_run_with_no_builder_session_and_one_verdict(self):
        row = summary_row(dict(self.META, gate={"repaired": True}), {"sessions": self.SESSIONS[2:]}, {"verdict": "pass"}, None, "qwen")
        self.assertEqual((row["slot-s"], row["Qwen out tok"], row["peak ctx"], row["test s"], row["gate"], row["verdict"], row["verifier $"], row["holdouts"]),
                         (0, "0", "0", 0, "repair", "pass", "$0.00", "—/—"))


class WhatASpanSaysOfARecord(unittest.TestCase):
    def test_a_ticket_a_fix_a_retry_and_an_outcome(self):
        self.assertEqual(facts(Ticket("T-1", "repo", "0123456789abcdef", "text")), {"ticket": "T-1", "base": "0123456789ab"})
        fixed = FixResult(Change(1, ""), sent=3, outcomes={1: "fixed", 2: "not_reproduced", 3: "fixed"}, changed=True)
        self.assertEqual(facts(fixed), {"sent": 3, "changed": True, "reverted": False, "fixed": 2, "not_reproduced": 1})
        held, carried = RetryResult(Change(2, "diff --git a/a.py b/a.py\n"), (), findings_sent=2), RetryResult(Change(2, ""), (), carried_over="nothing new")
        self.assertEqual((facts(held)["held"], facts(held)["findings_sent"], facts(held)["files"], facts(carried)["held"]), (True, 2, 1, False))
        self.assertEqual(facts(Outcome(True, 2, None)), {"passed": True, "outcome": "PASS: ready to merge", "decided_by_revision": 2})
        self.assertEqual(facts(Verdict("pass", True, True, carried_over="x"))["carried_over"], True)
        self.assertEqual(facts("not a record"), {})


class ThePlansSizeRule(unittest.TestCase):
    def part(self, *files):
        return {"shards": [{"id": "a", "write_files": list(files)}]}

    def test_a_file_is_long_only_past_eight_hundred_lines(self):
        lines = {"app/one.py": 800, "app/two.py": 801, "app/three.py": 801}
        self.assertEqual(planning.too_big(self.part("app/one.py", "app/two.py"), lines.get), [], "one long file and one of exactly 800")
        refused = planning.too_big(self.part("app/two.py", "app/three.py"), lines.get)
        self.assertEqual(refused, ["part a changes 2 source files (two.py: 801 lines, three.py: 801 lines); the limit is two, with at most one over 800 lines"])

    def test_tests_and_docs_do_not_count_toward_a_parts_size(self):
        files = ("app/one.py", "app/two.py", "app/tests/test_one.py", "docs/notes.py", "README.md")
        self.assertEqual(planning.too_big(self.part(*files), lambda path: 10), [])

    def test_file_names_are_made_relative_to_the_repo_once(self):
        plan, overlap = planning.tidy({"shards": [{"id": "a", "write_files": ["repo/app/repo/x.py", "/app/y.py"], "read_files": ["repo/app/z.py"]},
                                                  {"id": "b", "write_files": ["app/y.py"]}]}, "repo")
        self.assertEqual((plan["shards"][0]["write_files"], plan["shards"][0]["read_files"], plan["shards"][1]["read_files"], overlap),
                         (["app/repo/x.py", "app/y.py"], ["app/z.py"], [], ["app/y.py: a and b"]))
