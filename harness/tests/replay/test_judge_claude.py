"""The Claude judge adapter with everything but the model call done again."""
import json
import re
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from openfactory.adapters.outbound.judge_claude import ClaudeJudge, saved_base_suite
from openfactory.adapters.outbound.run_folder import RunFolder, score_json
from openfactory.domain.records import Change, JudgeCase
from tests.support import at_fixture, RUNS, SAVED, TICKETS, repo_path


class TheClaudeJudgeOnEverySavedRun(unittest.TestCase):
    """The first verdict of each saved run, with everything but the model call done again: the review folder is
    prepared from the saved change, and the saved answer is read back through the adapter."""

    def test_the_review_folder_and_the_score_are_what_the_old_code_made(self):
        for run in SAVED:
            with self.subTest(run=f"{run.parent.name}/{run.name}"), tempfile.TemporaryDirectory() as tmp:
                store, real = RunFolder(run), TICKETS.ticket(run.parent.name)
                ticket = at_fixture(real)                       # the same ticket, at the commit this repo has for its base
                saved = json.loads((store.out / "score.json").read_text())
                was = RUNS / "grade" / saved["grade_id"]
                last_gate = store.gates()[-1]
                junit = store.out / "junit" / f"after{'-repaired' if last_gate['repaired'] else ''}-{ticket.repo}-{ticket.suite}.xml"
                case = JudgeCase(ticket, Change(1, (store.out / "change.diff").read_text()),
                                 replace(store.attempts()[0].check, junit=str(junit)), (store.out / "report.md").read_text())
                opus = ClaudeJudge(repo_path(), Path(tmp) / "grade", Path(tmp), lambda t: saved_base_suite(RUNS)(real), TICKETS.path, new_id=lambda: saved["grade_id"])
                ready = opus.prepare(case)
                try:
                    # the saved prompt names the review folder where it was on the day
                    then = re.search(r"(/[^\s\"']*/grade)/" + saved["grade_id"], (was / "prompt.md").read_text()).group(1)
                    here = lambda text: text.replace(str(Path(tmp) / "grade"), then).replace(ticket.base, real.base).replace(ticket.base[:9], real.base[:9])
                    # compared without printing: a verifier prompt can hold the holdout checks
                    self.assertTrue(here(ready.prompt) == (was / "prompt.md").read_text(), "the verifier prompt differs")
                    self.assertEqual(here(ready.settings.read_text()), (was / "verifier.settings.json").read_text())
                    for name in ("review/gates.json", f"review/{ticket.repo}.diff", "ticket/ticket.md"):
                        self.assertEqual((ready.folder / name).read_text(), (was / name).read_text(), name)
                    verdict = opus.read(ready, case, store.out / "verifier.jsonl", seconds=saved["verifier_s"])
                finally:
                    subprocess.run(["git", "-C", str(repo_path()), "worktree", "remove", "--force", str(ready.folder / "work" / ticket.repo)], capture_output=True)
                saved.pop("sub_verify_catch")                   # counted by the stage, not by the judge
                mine = json.loads(json.dumps(score_json(verdict)))
                # the prompt names the review folder, and this one sits under a longer temporary path
                self.assertEqual(len(here(ready.prompt)), saved["verifier_prompt_chars"])
                mine.pop("verifier_prompt_chars"), saved.pop("verifier_prompt_chars")
                self.assertEqual(mine, saved)
