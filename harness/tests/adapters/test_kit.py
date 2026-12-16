"""The kit (../../kit): what a ticket with no production snapshot is checked and judged with.

It has a snapshot's layout, so the judge and the pod kit read it as they read one. These tests hold it to what
those two read, and run its two scripts for real on a small project made here.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from openfactory.adapters.outbound import factory_code
from openfactory.adapters.outbound.judge_claude import HOLDOUT_MARK, ClaudeJudge
from openfactory.adapters.outbound.plain_suites import PlainSuites, checker_class
from openfactory.adapters.outbound.pod_kit import ENV_PATHS, KitBuilder
from openfactory.adapters.outbound.telemetry import factory_spans
from openfactory.domain.records import Ticket

KIT = factory_code.HARNESS_DIR / "kit"
TICKET = Ticket(id="KIT-0", repo="bookshelf", base="0" * 40, text="", suite="library", app="apps/library")
JUNIT = """<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="pytest" tests="3">
<testcase classname="tests.test_a" name="test_fine" time="0.001"/>
<testcase classname="tests.test_a" name="test_bad" time="0.001"><failure message="x">boom</failure></testcase>
<testcase classname="tests.test_b" name="test_broken" time="0.001"><error message="y">bang</error></testcase>
</testsuite></testsuites>"""
REPORT = "STATUS: done\nCHANGED: loans.py\nTESTS: 12 passed\nACCEPTANCE: 1-4 met\nBLOCKERS: none\n"
FACTS = {"changed_lines": 40, "test_lines": 30, "files": ["M\tloans.py"], "forbidden": [], "secrets": [],
         "test_edits": [], "new_failures": [], "suites": {}}


def gates():
    return factory_code.module(TICKET, "gates")


class WhereTheKitStands(unittest.TestCase):
    def test_a_ticket_without_a_snapshot_gets_the_kit(self):
        self.assertEqual(factory_code.snapshot(TICKET), KIT)

    def test_its_modules_come_from_the_kit(self):
        self.assertEqual(Path(gates().__file__).parent, KIT / "rules")

    def test_a_ticket_of_the_kit_is_checked_without_a_container(self):
        self.assertIs(checker_class(TICKET), PlainSuites)

    def test_it_says_where_it_came_from(self):
        self.assertTrue((KIT / "SOURCE").read_text().strip())

    def test_it_has_no_span_builder_so_a_round_keeps_no_spans(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(factory_spans(TICKET, "run-1", ["build#a=nothing.jsonl"], Path(tmp)), [])


class TheGateRules(unittest.TestCase):
    def test_a_junit_report_gives_the_tests_that_failed_or_errored_and_how_many_ran(self):
        self.assertEqual(gates().junit_failures(JUNIT),
                         ({"tests.test_a::test_bad", "tests.test_b::test_broken"}, 3))

    def test_an_empty_report_is_no_tests(self):
        self.assertEqual(gates().junit_failures(""), (set(), 0))

    def test_a_test_the_base_already_fails_is_not_the_changes(self):
        self.assertEqual(gates().new_failures(["t::old"], ["t::old", "t::new", "t::also"]), ["t::also", "t::new"])

    def test_the_builders_report_is_read_for_its_status_and_its_missing_fields(self):
        self.assertEqual(gates().report(REPORT), ("done", []))
        self.assertEqual(gates().report("**STATUS:** blocked\nCHANGED: nothing\n"),
                         ("blocked", ["TESTS", "ACCEPTANCE", "BLOCKERS"]))
        self.assertEqual(gates().report(""), ("", ["STATUS", "CHANGED", "TESTS", "ACCEPTANCE", "BLOCKERS"]))

    def test_a_clean_change_passes_the_gates(self):
        record = gates().evaluate(status="done", missing_fields=[], per_repo={"bookshelf": dict(FACTS)})
        self.assertEqual((record["ok"], record["hard"], record["fix"], record["status"]), (True, [], [], "done"))
        self.assertEqual(record["repos"]["bookshelf"]["changed_lines"], 40)

    def test_a_new_failure_is_something_to_fix_and_is_named(self):
        facts = dict(FACTS, new_failures=["bookshelf: tests.test_a::test_bad"])
        record = gates().evaluate(status="done", missing_fields=[], per_repo={"bookshelf": facts})
        self.assertEqual((record["ok"], record["hard"]), (False, []))
        self.assertEqual(len(record["fix"]), 1)
        self.assertIn("tests.test_a::test_bad", record["fix"][0])

    def test_what_stops_a_change_outright(self):
        stopped = lambda **facts: gates().evaluate(status=facts.pop("status", "done"),
                                                   missing_fields=facts.pop("missing", []),
                                                   per_repo={"bookshelf": dict(FACTS, **facts)})["hard"]
        self.assertIn("TESTS", stopped(missing=["TESTS"])[0])
        self.assertIn("blocked", stopped(status="blocked")[0])
        self.assertIn(str(gates().MAX_CHANGED_LINES), stopped(changed_lines=gates().MAX_CHANGED_LINES + 1)[0])
        self.assertIn(".github/workflows/ci.yml", stopped(forbidden=[".github/workflows/ci.yml"])[0])
        self.assertIn("private key", stopped(secrets=["private key"])[0])
        self.assertEqual(stopped(changed_lines=0, test_lines=0), ["the builder changed nothing"])
        self.assertEqual(stopped(changed_lines=0, test_lines=5), [])

    def test_lines_are_counted_apart_for_code_and_for_tests(self):
        numstat = "10\t2\tbookshelf/loans.py\n7\t0\ttests/test_loans.py\n-\t-\tcover.png\n"
        self.assertEqual(gates().changed_lines(numstat), 12)
        self.assertEqual(gates().changed_lines(numstat, tests=True), 7)

    def test_a_changed_or_removed_test_file_is_an_edit_and_a_new_one_is_not(self):
        names = "M\ttests/test_loans.py\nA\ttests/test_new.py\nD\ttests/conftest.py\nM\tbookshelf/loans.py\n"
        self.assertEqual(gates().test_edits(names), ["M tests/test_loans.py", "D tests/conftest.py"])

    def test_the_ci_folder_is_never_touched(self):
        self.assertEqual(gates().forbidden_paths("M\t.github/workflows/ci.yml\nM\tREADME.md\n"),
                         [".github/workflows/ci.yml"])

    def test_a_credential_shape_on_an_added_line_is_found(self):
        key = "AKIA" + "ABCDEFGHIJKLMNOP"
        diff = f"+++ b/x.py\n+KEY = '{key}'\n-OLD = '{key}'\n context\n"
        self.assertEqual(gates().secrets_in(diff), ["aws access key"])
        self.assertEqual(gates().secrets_in(f"-OLD = '{key}'\n"), [])


class TheHoldoutChecks(unittest.TestCase):
    def split(self, text):
        return factory_code.module(TICKET, "services").split_checks(text)

    def test_each_list_item_is_one_check_with_its_own_lines(self):
        lead, checks = self.split("Run each.\n1. first\n   more\n- second\n* third\n")
        self.assertEqual(lead, "Run each.")
        self.assertEqual(checks, ["first\n   more", "second", "third"])

    def test_text_with_no_list_is_one_check(self):
        self.assertEqual(self.split("just this\n"), (None, ["just this"]))


class WhatTheJudgeReads(unittest.TestCase):
    def judge(self, tmp):
        return ClaudeJudge(Path(tmp), Path(tmp), Path(tmp), lambda ticket: {}, Path(tmp) / "tickets")

    def test_the_prompt_is_filled_in_and_names_the_review_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "review-1"
            prompt, holdouts = self.judge(tmp).prompt(TICKET, folder, folder / "notes.md")
        self.assertEqual(holdouts, 0)
        self.assertNotRegex(prompt, r"\{[a-z_]+\}")
        self.assertNotIn("holdout", prompt.lower())
        for piece in ("KIT-0", f"{folder}/work/bookshelf", f"{folder}/ticket/ticket.md", f"{folder}/review/gates.json",
                      "`run-tests bookshelf library`", str(folder / "notes.md")):
            self.assertIn(piece, prompt)

    def test_the_holdout_checks_are_numbered_for_a_ticket_that_has_some(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "tickets" / "KIT-0").mkdir(parents=True)
            (Path(tmp) / "tickets" / "KIT-0" / "holdouts.verifier-only.md").write_text("- one\n- two\n")
            prompt, holdouts = self.judge(tmp).prompt(TICKET, Path(tmp) / "r", Path(tmp) / "r" / "notes.md")
        self.assertEqual(holdouts, 2)
        self.assertIn("H1. one", prompt)
        self.assertIn("H2. two", prompt)
        self.assertNotRegex(prompt, r"\{[a-z_]+\}")

    def test_the_prompt_file_marks_its_holdout_section_once(self):
        self.assertEqual((KIT / "prompts" / "verifier.md").read_text().count(HOLDOUT_MARK), 1)

    def test_the_verifier_may_run_tests_and_write_only_its_notes(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder, notes = Path(tmp) / "r", Path(tmp) / "r" / "work" / "bookshelf" / ".loop" / "verification.md"
            settings = self.judge(tmp).settings(TICKET, folder, notes)
        allowed, denied = settings["permissions"]["allow"], settings["permissions"]["deny"]
        self.assertIn("Bash(run-tests*)", allowed)
        self.assertIn(f"Write(/{notes})", allowed)
        self.assertIn(f"Edit(/{folder}/ticket/**)", denied)
        self.assertFalse([rule for rule in allowed if rule.startswith(("Write", "Edit")) and str(notes) not in rule])
        self.assertNotIn("hooks", settings)

    def test_the_verdict_schema_asks_for_what_the_harness_reads(self):
        schema = json.loads((KIT / "verdict.schema.json").read_text())
        self.assertEqual(schema["properties"]["verdict"]["enum"], ["pass", "fix", "blocked"])
        for field in ("summary", "criteria", "findings", "holdouts"):
            self.assertIn(field, schema["properties"])
        self.assertEqual(schema["properties"]["holdouts"]["items"]["properties"]["result"]["enum"],
                         ["pass", "fail", "cannot-tell"])


class WhatABuilderIsGiven(unittest.TestCase):
    def test_a_packet_for_a_kit_ticket_has_the_kits_suites_and_permissions(self):
        from openfactory.adapters.outbound.pod_packet import PacketWriter
        writer = PacketWriter()
        self.assertIn("`run-tests bookshelf library` (cwd apps/library; default: pytest tests -q", writer.suite_list(TICKET))
        allowed = writer.settings(TICKET, "/home/builder/runs/x")["permissions"]
        self.assertIn("Bash(run-tests*)", allowed["allow"])
        self.assertIn("Edit(//home/builder/runs/x/ticket/**)", allowed["deny"])
        self.assertIn("Bash(git push*)", allowed["deny"])


class TheTwoScripts(unittest.TestCase):
    """run-tests and remove-file, run for real on a project made here. Each suite's python is a venv's in a real
    round; here it is this python under the venv's name, so nothing is installed."""

    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.work = self.tmp / "work"
        tests = self.work / "bookshelf" / "apps" / "library" / "tests"
        tests.mkdir(parents=True)
        (tests / "__init__.py").write_text("")
        (tests / "test_a.py").write_text("def test_fine():\n    assert True\n\ndef test_bad():\n    assert 1 == 2\n")
        self.checker = PlainSuites(None, self.tmp / "out", self.tmp / "runs", None)
        python = self.checker.deps(TICKET) / "bookshelf" / "library" / "bin" / "python"
        python.parent.mkdir(parents=True)
        python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
        python.chmod(0o755)

    def test_the_pod_kit_can_make_both_scripts_read_their_paths_from_the_environment(self):
        (self.tmp / "kit" / "tools" / "pyplug").mkdir(parents=True)
        KitBuilder(self.tmp, self.tmp).copy_the_tools(self.tmp / "kit", KIT)
        for name, swaps in ENV_PATHS.items():
            made = (self.tmp / "kit" / "tools" / name).read_text()
            for _fixed, from_env in swaps:
                self.assertIn(from_env, made)
        self.assertEqual(json.loads((self.tmp / "kit" / "tools" / "profiles.json").read_text()),
                         json.loads((KIT / "profiles.json").read_text()))

    def test_a_suite_runs_on_a_copy_and_its_report_is_read(self):
        out = self.tmp / "out"
        args = ["bookshelf", "library", "--junit", "/out/junit/after.xml"]
        ran = self.checker.in_docker(TICKET, self.work, args, out, "suite-check-01")
        self.assertEqual(ran["rc"], 1)
        failed, total = self.checker._read(TICKET, out / "junit" / "after.xml")
        self.assertEqual((failed, total), ({"tests.test_a::test_bad"}, 2))
        self.assertIn("1 failed, 1 passed", (out / "suite-check-01.log").read_text())
        left_behind = [p.name for p in self.work.rglob("*") if p.name in ("__pycache__", ".pytest_cache")]
        self.assertEqual(left_behind, [])

    def test_arguments_after_the_dashes_replace_the_suites_own(self):
        args = ["bookshelf", "library", "--junit", "/out/junit/one.xml", "--", "tests", "-k", "test_fine", "-q"]
        ran = self.checker.in_docker(TICKET, self.work, args, self.tmp / "out", "verification-check-01")
        self.assertEqual(ran["rc"], 0)
        self.assertEqual(self.checker._read(TICKET, self.tmp / "out" / "junit" / "one.xml"), (set(), 1))

    def test_a_suite_with_no_python_says_so(self):
        (self.checker.deps(TICKET) / "bookshelf" / "library" / "bin" / "python").unlink()
        ran = self.checker.in_docker(TICKET, self.work, ["bookshelf", "library"], self.tmp / "out", "x")
        self.assertEqual(ran["rc"], 2)
        self.assertIn("no installed dependencies", ran["stdout"])

    def test_nothing_is_needed_from_docker_before_a_round(self):
        self.assertIsNone(self.checker.preflight(TICKET))

    def remove(self, *paths, cwd=None):
        tools = self.checker.tools(TICKET)
        env = dict(os.environ, LAB_WORK=str(self.work), LAB_PROFILES=str(KIT / "profiles.json"))
        return subprocess.run([sys.executable, str(tools / "remove-file"), *paths], cwd=cwd or self.work / "bookshelf",
                              env=env, capture_output=True, text=True)

    def test_a_file_of_the_repo_can_be_removed(self):
        ran = self.remove("apps/library/tests/test_a.py")
        self.assertEqual((ran.returncode, ran.stdout.strip()), (0, "removed apps/library/tests/test_a.py"))
        self.assertFalse((self.work / "bookshelf" / "apps" / "library" / "tests" / "test_a.py").exists())

    def test_anything_else_is_refused_and_then_nothing_is_removed(self):
        (self.tmp / "outside.txt").write_text("keep")
        (self.work / "bookshelf" / ".git").mkdir()
        (self.work / "bookshelf" / ".git" / "config").write_text("keep")
        (self.work / "bookshelf" / "way-out").symlink_to(self.tmp)
        for refused in ("apps", "nothing-here.py", str(self.tmp / "outside.txt"), ".git/config",
                        "../../outside.txt", "way-out/outside.txt"):
            ran = self.remove("apps/library/tests/test_a.py", refused)
            self.assertEqual(ran.returncode, 2, refused)
            self.assertIn("refused", ran.stderr, refused)
        self.assertTrue((self.work / "bookshelf" / "apps" / "library" / "tests" / "test_a.py").exists())
        self.assertTrue((self.tmp / "outside.txt").exists())


if __name__ == "__main__":
    unittest.main()
