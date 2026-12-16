"""The reasoning a stopped session saved, read back from dsh's zstd session file."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from openfactory.adapters.outbound.session_reasoning import answers_in, reasoning_of


def answer(*items):
    return json.dumps({"type": "assistant/message", "data": {"message": {"role": "assistant", "content": list(items)}}})


LINES = [json.dumps({"type": "step/start"}),
         answer({"type": "reasoning", "text": "First read the ticket.\n"}, {"type": "tool-call", "name": "read"}),
         json.dumps({"type": "tool/result", "data": {"text": "file text"}}),
         answer({"type": "reasoning", "text": "Plan: edit seat_pool.py"}, {"type": "text", "text": "Starting."}),
         answer({"type": "tool-call", "name": "bash"}),
         "not json"]


class TheAnswersInASessionFile(unittest.TestCase):
    def test_reasoning_and_text_are_kept_in_order_and_tool_calls_and_results_are_not(self):
        self.assertEqual(answers_in(LINES), ["First read the ticket.", "Plan: edit seat_pool.py\nStarting."])


@unittest.skipIf(shutil.which("zstd") is None, "no zstd on this machine")
class TheSessionsFolder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "out"

    def session(self, session_id, lines):
        folder = self.out / "dsh-sessions" / f"--home-builder-runs-{session_id}-work--" / "session-1"
        folder.mkdir(parents=True)
        plain = folder / "session.v4.jsonl"
        plain.write_text("\n".join(lines) + "\n")
        subprocess.run(["zstd", "-q", "--rm", str(plain), "-o", str(plain) + ".zstd"], check=True)

    def test_only_this_session_folder_is_read(self):
        self.session("t-1-d1-a", LINES)
        self.session("t-1-d1-b", [answer({"type": "reasoning", "text": "another session"})])
        self.assertEqual(reasoning_of(self.out, "t-1-d1-a"), "First read the ticket.\n\nPlan: edit seat_pool.py\nStarting.")

    def test_the_answer_cut_at_the_stop_comes_last(self):
        self.session("t-1-d1-a", LINES)
        (self.out / "partial-stop.txt").write_text("So the first edit is in seat_pool.py, then")
        self.assertTrue(reasoning_of(self.out, "t-1-d1-a").endswith("Starting.\n\nSo the first edit is in seat_pool.py, then"))

    def test_no_folder_is_no_reasoning(self):
        self.assertEqual(reasoning_of(self.out, "t-1-d1-a"), "")
