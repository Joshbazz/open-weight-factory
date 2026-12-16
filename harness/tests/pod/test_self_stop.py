"""The pod's self-stop, run here with a stand-in for the command that stops the machine."""
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from tests.support import HARNESS

SCRIPT = HARNESS / "pod" / "self-stop.sh"


class TheSelfStop(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.env = {**os.environ, "SELF_STOP_HEARTBEAT": str(self.folder / "heartbeat"), "SELF_STOP_EVERY": "1",
                    "SELF_STOP_LOG": str(self.folder / "log"), "SELF_STOP_ONCE": "1",
                    "SELF_STOP_CMD": f"touch {self.folder / 'stopped'}"}

    def start(self, limit):
        running = subprocess.Popen(["bash", str(SCRIPT), str(limit)], env=self.env)
        self.addCleanup(running.kill)
        return running

    def test_it_stops_the_machine_when_the_heartbeat_goes_stale(self):
        running = self.start(limit=1)
        running.wait(timeout=15)
        self.assertTrue((self.folder / "stopped").exists(), "the stop command was run")
        log = (self.folder / "log").read_text()
        self.assertIn("armed: stop after 1s", log)
        self.assertRegex(log, r"no heartbeat for \d+s \(limit 1s\): stopping this machine")
        self.assertIn("the stop command ended with exit 0", log)

    def test_it_leaves_the_machine_alone_while_the_laptop_keeps_beating(self):
        running = self.start(limit=3)
        for _ in range(6):
            time.sleep(1)
            (self.folder / "heartbeat").touch()
        self.assertIsNone(running.poll(), "still watching")
        self.assertFalse((self.folder / "stopped").exists())

    def test_it_will_not_start_without_a_way_to_stop_the_machine(self):
        self.env.pop("SELF_STOP_CMD")
        refused = subprocess.run(["bash", str(SCRIPT), "5"], env=self.env, capture_output=True, text=True, timeout=10)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("SELF_STOP_CMD must be the command that stops this machine", refused.stderr)


if __name__ == "__main__":
    unittest.main()
