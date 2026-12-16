"""The Mac laptop adapter's read of docker, against a scripted subprocess."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from openfactory.adapters.outbound.laptop_power import MacLaptop


def answers(info_rc=0, listed="", missing=False, hangs=False):
    def run(command, **kwargs):
        if missing:
            raise FileNotFoundError("docker")
        if hangs:
            raise subprocess.TimeoutExpired(command, 30)
        out = listed if command[:3] == ["docker", "image", "ls"] else ""
        rc = info_rc if command[:2] == ["docker", "info"] else 0
        return subprocess.CompletedProcess(command, rc, stdout=out, stderr="")
    return run


class CanItCheckRounds(unittest.TestCase):
    def says(self, snapshots=("T-1",), **how):
        with tempfile.TemporaryDirectory() as folder, mock.patch("subprocess.run", answers(**how)):
            for name in snapshots:
                (Path(folder) / name).mkdir()
            return MacLaptop(Path(folder)).cannot_check_rounds()

    def test_docker_up_with_the_image_is_ready(self):
        self.assertIsNone(self.says(listed="3f2a1b\n"))

    def test_each_way_it_is_not(self):
        self.assertIn("start Docker Desktop", self.says(info_rc=1))           # S47: Docker Desktop not running
        self.assertIn("no lab003-suite:1", self.says(listed=""))
        self.assertIn("not installed", self.says(missing=True))
        self.assertIn("did not answer", self.says(hangs=True))

    def test_a_tree_with_no_factory_snapshot_needs_no_docker(self):
        # every ticket there is checked with the kit's plain suites, in a venv
        self.assertIsNone(self.says(snapshots=(), missing=True))
        with mock.patch("subprocess.run", answers(missing=True)):
            self.assertIsNone(MacLaptop(Path("/nowhere/factory")).cannot_check_rounds())


if __name__ == "__main__":
    unittest.main()
