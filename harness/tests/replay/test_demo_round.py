"""The two recorded rounds of DEMO-001 (2026-12-15) replay on any machine: no run folder of its own, no sample repo
made beforehand, no docker, no network, no key. This is what a visitor's first command does.

Round 1 (v11, plan `demo`): sent back twice, FAIL. Round 2 (v12, plan `demo2`): the reviewers' findings fixed, sent
back once, PASS."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[2]
KEPT = HARNESS / "tests" / "fixtures" / "runs" / "DEMO-001"
NO_SOCKETS = ("import socket, sys\n"
              "def refuse(*a, **k): raise AssertionError('a replay opened a socket')\n"
              "socket.socket = socket.create_connection = refuse\n"
              "from openfactory.adapters.inbound.cli import main\n"
              "sys.exit(main(['replay', 'DEMO-001', sys.argv[1]]))\n")


class Replays:
    REP, RECORDED, EXIT = "", "", 0

    @classmethod
    def setUpClass(cls):
        cls.saved = KEPT / f"D-{cls.REP}"
        cls.empty = Path(tempfile.mkdtemp(prefix="openfactory-nothing-here-"))
        cls.addClassCleanup(shutil.rmtree, cls.empty, ignore_errors=True)
        git = Path(shutil.which("git")).parent
        # a machine with git and nothing else: no docker, no runpodctl, no claude, no key, no folders of its own
        cls.env = {"PATH": f"{git}:/usr/bin:/bin", "HOME": str(cls.empty), "LAB_RUNS": str(cls.empty / "runs"),
                   "LAB_REPO": str(cls.empty / "bookshelf")}
        cls.ran = subprocess.run([sys.executable, "-c", NO_SOCKETS, cls.REP], cwd=HARNESS, env=cls.env, capture_output=True,
                                 text=True)
        cls.said = json.loads(cls.ran.stdout) if cls.ran.stdout.strip() else {}

    def test_replay_gives_recorded_outcome(self):
        recorded = json.loads((self.saved / "out" / "ready.json").read_text())["post"]
        self.assertEqual(recorded, self.RECORDED)
        self.assertEqual(self.ran.returncode, 0, self.ran.stderr[-2000:])
        self.assertEqual((self.said["replayed"], self.said["saved"], self.said["same"]), (recorded, recorded, True))

    def test_replay_writes_every_record_file(self):
        kept = {f.name for f in (self.saved / "out").iterdir() if f.is_file()}
        made_by_the_real_things = {"verifier.jsonl", "verifier-2.jsonl", "spans.jsonl", "ledger.jsonl", "env.json",
                                   "timeline.jsonl", "plan.json", "report.md", "verification.md",
                                   "verification-2.md"}
        missing = kept - made_by_the_real_things - set(self.said.get("files_written", ()))
        self.assertEqual(missing, set())

    def test_replay_says_where_the_round_came_from(self):
        self.assertEqual(self.said["from"], f"the round kept with the harness (tests/fixtures/runs/DEMO-001/D-{self.REP})")

    def test_replay_without_docker(self):
        self.assertIsNone(shutil.which("docker", path=self.env["PATH"]))
        self.assertEqual(self.ran.returncode, 0, self.ran.stderr[-2000:])

    def test_replay_opens_no_socket_and_reads_no_key(self):
        self.assertFalse({"ANTHROPIC_API_KEY", "RUNPOD_API_KEY"} & set(self.env))
        self.assertNotIn("opened a socket", self.ran.stderr)
        self.assertEqual(self.ran.returncode, 0, self.ran.stderr[-2000:])

    def test_replay_leaves_nothing_behind(self):
        self.assertEqual(sorted(p.name for p in self.empty.iterdir()), [])


class TheRoundThatFailedReplays(Replays, unittest.TestCase):
    REP, RECORDED = "1", "FAIL: needs a person (draft PR)"


class TheRoundThatPassedReplays(Replays, unittest.TestCase):
    REP, RECORDED = "2", "PASS: ready to merge"

    def test_the_reviewers_findings_were_fixed_before_the_judge(self):
        review = json.loads((self.saved / "out" / "part-review.json").read_text())
        self.assertEqual(len(review["kept"]), 2)
        self.assertIn("change-before-partfix.diff", self.said["files_written"])


if __name__ == "__main__":
    unittest.main()
