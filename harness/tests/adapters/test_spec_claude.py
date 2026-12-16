"""The spec writer and grader as sessions of the claude command, with everything but the model call checked."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from openfactory import bootstrap
from openfactory.adapters.outbound import spec_claude
from openfactory.adapters.outbound.cases_git import GitCases
from openfactory.adapters.outbound.spec_claude import ClaudeSpecGrader, ClaudeSpecWriter
from openfactory.domain.spec_cases import SpecCase, SpecDraft

CASE = SpecCase("2026-11-12-a-case", "a-case", "pre-ticket", "THE-TRIGGER", "THE-QUESTION", expected=("SECRET-FACT",),
                must_not=("SECRET-WRONG",), access=("SECRET-ACCESS",))


def a_repo(folder: Path) -> tuple[Path, str]:
    git = lambda *a, env=None: subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a],
                                              check=True, capture_output=True, text=True, env=env).stdout.strip()
    folder.mkdir()
    git("init", "-q")
    case = folder / "apps/factory/evals/investigations/2026-11-12-a-case"
    for when, files in (("2026-11-10T12:00:00-05:00", {"code.py": "old\n"}),
                        ("2026-11-13T12:00:00-05:00", {"code.py": "fixed\n", "CASE": "---\nid: a-case\nkind: pre-ticket\nquestion: q\n---\n"})):
        for name, text in files.items():
            target = case / "case.md" if name == "CASE" else folder / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)
        git("add", "-A")
        stamped = {"GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when, "PATH": "/usr/bin:/bin:/opt/homebrew/bin", "HOME": str(folder)}
        git("commit", "-q", "-m", "c", env=stamped)
    return folder, git("rev-list", "--max-parents=0", "HEAD")


class TheCasesInGit(unittest.TestCase):
    def test_a_case_is_read_from_the_branch_and_the_writer_gets_the_commit_from_before_its_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, first = a_repo(Path(tmp) / "repo")
            cases = GitCases(repo, ref="HEAD", folder="apps/factory/evals/investigations")
            self.assertEqual(cases.names(), ["2026-11-12-a-case"])
            case = cases.case("2026-11-12-a-case")
            self.assertEqual((case.kind, cases.commit_before(case)), ("pre-ticket", first))


class TheWriterAndTheGrader(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo, self.first = a_repo(Path(self.tmp.name) / "repo")
        self.out = Path(self.tmp.name) / "out"
        self.out.mkdir()

    def test_the_writer_reads_the_old_code_read_only_and_is_never_told_the_answer(self):
        seen = {}

        def session(command, cwd, stdout, **rest):
            seen.update(prompt=command[command.index("-p") + 1], tools=command[command.index("--tools") + 1:][:3],
                        code=(Path(cwd) / "repo" / "code.py").read_text(), case_there=(Path(cwd) / "repo" / "apps").exists(),
                        settings=json.loads(Path(command[command.index("--settings") + 1]).read_text()))
            answer = {"ticket_md": "# T", "facts": [{"fact": "f", "evidence": "code.py"}], "not_read": ["db"], "ask_a_person": []}
            stdout.write(json.dumps({"type": "result", "structured_output": answer, "total_cost_usd": 1.5, "num_turns": 7, "duration_ms": 60000}) + "\n")

        really = subprocess.run                           # git still runs for real; only the claude command is stood in for
        either = lambda command, **kw: session(command, **kw) if command[0] == "claude" else really(command, **kw)
        with mock.patch.object(spec_claude.subprocess, "run", side_effect=either):
            draft = ClaudeSpecWriter(self.repo, self.out).write(CASE, self.first)
        self.assertEqual((seen["code"], seen["case_there"], seen["tools"]), ("old\n", False, ["Read", "Grep", "Glob"]))
        self.assertIn("THE-QUESTION", seen["prompt"])
        for answer in ("SECRET-FACT", "SECRET-WRONG", "SECRET-ACCESS"):
            self.assertNotIn(answer, seen["prompt"])
        self.assertIn("Bash", seen["settings"]["permissions"]["deny"])
        self.assertEqual((draft.ticket_md, draft.not_read, draft.usage["writer"], draft.usage["usd"], draft.usage["turns"]), ("# T", ("db",), "claude", 1.5, 7))
        self.assertFalse((self.out / "root" / "repo").exists(), "the worktree is removed whatever the session did")

    def test_the_grader_is_given_the_answer_and_the_draft_and_may_use_no_tool(self):
        seen = {}

        def session(command, stdout, **rest):
            seen.update(prompt=command[command.index("-p") + 1], has_tools="--tools" in command,
                        settings=json.loads(Path(command[command.index("--settings") + 1]).read_text()))
            marks = {"expected": [{"found": True, "where": "ticket"}], "must_not": [{"present": False, "where": "absent"}]}
            stdout.write(json.dumps({"type": "result", "structured_output": marks, "total_cost_usd": 0.2, "num_turns": 1, "duration_ms": 9000}) + "\n")

        draft = SpecDraft(ticket_md="THE-TICKET", facts=({"fact": "THE-FACT", "evidence": "a.py"},), not_read=("THE-GAP",))
        with mock.patch.object(spec_claude.subprocess, "run", side_effect=lambda command, **kw: session(command, **kw)):
            marks = ClaudeSpecGrader(self.out).grade(CASE, draft)
        for part in ("SECRET-FACT", "SECRET-WRONG", "THE-TICKET", "THE-FACT", "THE-GAP"):
            self.assertIn(part, seen["prompt"])
        self.assertEqual((seen["has_tools"], seen["settings"]["permissions"]["allow"]), (False, []))
        self.assertEqual((marks["expected"][0]["found"], marks["must_not"][0]["present"], marks["usage"]["grader"]), (True, False, "claude"))


class WiredByName(unittest.TestCase):
    def test_the_spec_writer_has_the_same_two_names_as_the_judge_and_the_planner(self):
        self.assertEqual(sorted(bootstrap.SPEC_WRITERS), ["claude", "open-weight"])


if __name__ == "__main__":
    unittest.main()
