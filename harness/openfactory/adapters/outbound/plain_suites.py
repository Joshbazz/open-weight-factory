"""The Checker for a repo whose profile says `"container": false`: the suite in a plain venv on this machine.

The checker in suites.py runs a suite in the test container of the factory a ticket came from. A ticket of the
kit has no such container. Its suite runs the way the pod runs every suite: one venv per suite, made with the
profile's `install` arguments, and the snapshot's run-tests with its three paths read from the environment. So
this machine and the pod run the same script against the same kind of venv, and the pod is still held to this
machine's result before it is trusted (pod_matches_docker, whose name is from the container it is usually
compared with).

What is given up against the container: the network is not cut off and the tests are not limited to two CPUs.
The checkout is still copied before every run, so a test run never writes to the tree being reviewed.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from ...domain.records import Ticket
from . import factory_code
from .pod_kit import copy_with_settable_paths
from .suites import DockerError, Suites


class PlainSuites(Suites):
    """Suites, with the container's three jobs done without one: nothing to find before a round, a venv in place
    of the dependencies volume, and the suite run on a copy of the checkout."""

    def preflight(self, ticket: Ticket) -> None:
        return None

    def deps(self, ticket: Ticket) -> Path:
        """Where this base's venvs are kept: <runs>/deps/<base>/<repo>/<suite>."""
        return self.runs / "deps" / ticket.base[:12]

    def tools(self, ticket: Ticket) -> Path:
        """The snapshot's two scripts with their paths settable, made once per base, as the pod kit makes them."""
        tools = self.runs / "tools" / ticket.base[:12]
        if not (tools / "run-tests").exists():
            tools.mkdir(parents=True, exist_ok=True)
            copy_with_settable_paths(factory_code.snapshot(ticket), tools)
        return tools

    def _install_dependencies(self, ticket: Ticket, home: Path, tree: Path) -> None:
        """A venv per suite of the repo, with the profile's `install` arguments, once. A failed install leaves
        no venv, so the next call tries again."""
        said = []
        for suite in factory_code.profile(ticket)["suites"]:
            venv = self.deps(ticket) / ticket.repo / suite["name"]
            if (venv / "bin" / "python").exists():
                continue
            steps = ([sys.executable, "-m", "venv", str(venv)],
                     [str(venv / "bin" / "pip"), "install", "-q", "--disable-pip-version-check", *suite["install"]],
                     [str(venv / "bin" / "pip"), "freeze"])
            for step in steps:
                ran = subprocess.run(step, cwd=tree / suite["cwd"], text=True, capture_output=True, timeout=1800)
                said.append(f"$ {' '.join(step)}\n{ran.stdout}{ran.stderr}")
                if ran.returncode:
                    shutil.rmtree(venv, ignore_errors=True)
                    (home / "prep-deps.log").write_text("\n".join(said))
                    raise DockerError(f"installing the test dependencies failed, see {home / 'prep-deps.log'}")
        if said:
            (home / "prep-deps.log").write_text("\n".join(said))

    def in_docker(self, ticket: Ticket, work: Path, args: list, out: Path, name: str) -> dict:
        """The same contract as the container's: `work` holds the checkout with the change applied, it is copied
        before the tests run, and the log is kept as <out>/<name>.log. A junit path is given as the container
        would see it (/out/junit/x.xml) and is written under `out`."""
        out = Path(out)
        out.mkdir(parents=True, exist_ok=True)
        args = [str(out / arg[len("/out/"):]) if arg.startswith("/out/") else arg for arg in args]
        with tempfile.TemporaryDirectory(prefix="suite-") as scratch:
            copy = Path(scratch) / "work"
            shutil.copytree(work, copy, symlinks=True)
            env = {**os.environ, "LAB_WORK": str(copy), "LAB_DEPS": str(self.deps(ticket)),
                   "LAB_PROFILES": str(factory_code.snapshot(ticket) / "profiles.json"),
                   "PYTHONDONTWRITEBYTECODE": "1"}
            env.pop("PYTEST_PLUGINS", None)
            started = time.time()
            ran = subprocess.run([sys.executable, str(self.tools(ticket) / "run-tests"), *args], cwd=copy, env=env,
                                 text=True, capture_output=True, timeout=3600)
        (out / f"{name}.log").write_text(ran.stdout + ran.stderr)
        return {"rc": ran.returncode, "s": round(time.time() - started, 1), "stdout": ran.stdout, "stderr": ran.stderr}


class SuitesOfEachKind:
    """prepare-pod's checker: it is asked about several tickets, and each is answered by the checker of its own
    kind. Both kinds are made the same way and keep the pod's answers in the same file."""

    def __init__(self, *args, **kwargs):
        self._made = {kind: kind(*args, **kwargs) for kind in (Suites, PlainSuites)}

    def pod_matches_docker(self, ticket: Ticket) -> bool:
        return self._made[checker_class(ticket)].pod_matches_docker(ticket)


def checker_class(ticket: Ticket) -> type:
    """PlainSuites for a repo whose profile says it has no container, Suites for every other."""
    return Suites if factory_code.profile(ticket).get("container", True) else PlainSuites
