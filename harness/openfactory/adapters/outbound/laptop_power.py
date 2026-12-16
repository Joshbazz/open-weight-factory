"""The Laptop port on macOS: is this machine on mains power, and can it check a round's work?"""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Optional

from .suites import IMAGE


SNAPSHOTS = Path(__file__).resolve().parents[3] / "factory"


class MacLaptop:
    def __init__(self, snapshots: Path = SNAPSHOTS):
        self.snapshots = snapshots          # one folder per ticket that a production factory built

    def on_mains(self) -> Optional[bool]:
        """`pmset -g batt` names the source it is drawing from. None where there is no pmset."""
        try:
            said = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        if "AC Power" in said:
            return True
        return False if "Battery Power" in said else None

    def cannot_check_rounds(self) -> Optional[str]:
        """A round's suite and checks run in docker here, in the lab's test image. Docker must answer and have it.
        (`docker image ls -q`, as the round's own preflight: inspect-by-name is unreliable on Docker Desktop.)
        Where no ticket has a factory snapshot, every round is checked with the kit's plain suites, in a venv, and
        docker is not asked for."""
        if not (self.snapshots.is_dir() and any(self.snapshots.iterdir())):
            return None
        try:
            if subprocess.run(["docker", "info"], capture_output=True, text=True, timeout=30).returncode:
                return "docker is not running on this laptop: start Docker Desktop"
            listed = subprocess.run(["docker", "image", "ls", "-q", IMAGE], capture_output=True, text=True, timeout=30)
        except FileNotFoundError:
            return "docker is not installed on this laptop"
        except subprocess.SubprocessError:
            return "docker on this laptop did not answer within 30 s"
        if not listed.stdout.strip():
            return f"docker on this laptop has no {IMAGE}: rebuild it (RUNBOOK.md, once per machine)"
        return None
