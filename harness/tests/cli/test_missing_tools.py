"""A machine that lacks one of the programs the harness drives (`runpodctl` holds the provider's key, `claude` is
the planner and the judge) is told so in one line, before anything is rented or asked."""
import io
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

from openfactory.adapters.inbound import cli

HARNESS = Path(__file__).resolve().parents[2]


class AMachineWithoutItsTools(unittest.TestCase):
    def test_without_runpodctl_the_price_cannot_be_read_and_the_line_says_what_to_install(self):
        env = dict(os.environ, PATH="/nowhere")
        ran = subprocess.run([sys.executable, "-m", "openfactory", "quote-machine"], cwd=HARNESS, env=env,
                             capture_output=True, text=True)
        self.assertEqual(ran.returncode, 4, ran.stderr)
        said = json.loads(ran.stderr.strip().splitlines()[-1])
        self.assertEqual(said["error"], "not_ready")
        self.assertIn("`runpodctl`", said["message"])
        self.assertIn("nothing was rented", said["message"])
        self.assertEqual(ran.stdout, "")

    def test_a_command_that_needs_claude_and_does_not_find_it_says_so(self):
        missing = FileNotFoundError(2, "No such file or directory", "claude")
        said = io.StringIO()
        with mock.patch.object(cli, "summary", side_effect=missing), redirect_stderr(said):
            code = cli.main(["summary"])
        told = json.loads(said.getvalue())
        self.assertEqual((code, told["error"]), (4, "not_ready"))
        self.assertIn("`claude`", told["message"])
        self.assertIn("log in", told["message"])

    def test_a_file_of_the_harness_that_is_not_there_is_still_a_refusal(self):
        said = io.StringIO()
        with mock.patch.object(cli, "summary", side_effect=FileNotFoundError("no plan named x")), redirect_stderr(said):
            code = cli.main(["summary"])
        self.assertEqual((code, json.loads(said.getvalue())["error"]), (3, "refused"))


if __name__ == "__main__":
    unittest.main()
