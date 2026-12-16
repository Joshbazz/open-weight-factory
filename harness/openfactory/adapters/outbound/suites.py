"""The Checker for real: the factory's own `run-tests`, on the pod or in a container on this machine.

    in docker   the factory's test image, no network, two CPUs. The reference: the base suite always runs here.
    on the pod  the same run-tests on the pod's sixteen cores, from a clean clone with the change applied. About
                four times faster (S24 spent 8.2 of 36.4 minutes in laptop suite runs), but it is not the factory's
                container, so it has to earn its place each session: before its first use the bare base suite is
                run on the pod and must give the same failures and the same test count as docker did. If it does
                not, or a pod run goes wrong, docker is used and the reason is kept in <runs>/pod-gate.json.

Only failures the change introduced are reported: a test that already fails on the base is not the change's.
Every run keeps its junit report and its log in the round's out/ folder under a name of its own (check-01, ...).
"""
from __future__ import annotations

import json
import re
import secrets
import shlex
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from ...domain.records import Change, CheckResult, CiRun, OwnCheck, SuiteRun, TestList, Ticket
from . import factory_code
from .junit import test_list

IMAGE = "lab003-suite:1"
OWN_CHECK = re.compile(r'\*\*Verification:\*\*\s*`pytest\s+\S+\s+-k\s+"([^"]+)"`')
DOCKER_BROKEN = re.compile(r"Unable to find image|pull access denied|Cannot connect to the Docker daemon|"
                           r"docker: Error response from daemon|no such volume|Is the docker daemon running", re.I)
# Inside the container: a private copy of the checkout, then the factory's run-tests as the unprivileged user.
RUN_IN_CONTAINER = ("cp -a /src /work && chown -R loop:loop /work /out && cd /work && "
                    "exec runuser -u loop -- env PATH=/loop/bin:/usr/local/bin:/usr/bin:/bin "
                    "PYTHONDONTWRITEBYTECODE=1 HOME=/home/loop "
                    'python /loop/bin/run-tests "$@"')


RECORD_LOCK = threading.Lock()          # pod-gate.json is read and written from several threads

class DockerError(RuntimeError):
    """Docker itself failed. That is this machine, not the change: no repair should be sent for it (S19)."""


class Suites:
    def __init__(self, workspace, out: Path, runs: Path, ci, pod=None, use_pod: bool = False,
                 pod_home: str = "/home/builder", pod_workers: str = "6",
                 new_id: Callable[[], str] = lambda: secrets.token_hex(3), say: Callable[[str], None] = print):
        self.workspace, self.out, self.runs, self._ci = workspace, Path(out), Path(runs), ci
        self.pod, self.pod_home, self.pod_workers = pod, pod_home, pod_workers
        self.use_pod = use_pod and pod is not None
        self.new_id, self.say, self.count = new_id, say, 0

    # ------------------------------------------------------------------------------------------ the Checker port

    def suite(self, ticket: Ticket, change: Change) -> SuiteRun:
        base = self.base_suite(ticket)
        on_pod = self.pod_matches_docker(ticket)
        run = self._whole_suite(ticket, self.workspace.tree.parent, change.diff, self.out, self._next_name(), on_pod)
        new_failures = factory_code.module(ticket, "gates").new_failures(base["failed"], run["failed"])
        return SuiteRun(tests_run=run["run"], new_failures=tuple(new_failures), crashed=run["crashed"],
                        seconds=run["s"], junit=run["junit"])

    def own_check(self, ticket: Ticket, change: Change) -> Optional[OwnCheck]:
        """The ticket's **Verification:** line, a `pytest <dir> -k "<expr>"`, run the way the verifier runs it:
        those tests alone, in one process."""
        found = OWN_CHECK.search(ticket.text)
        if not found:
            return None
        expression = found.group(1)
        name = self._next_name()
        junit = self._junit(self.out, f"{name}-verification.xml")
        args = [ticket.repo, ticket.suite, "--junit", f"/out/junit/{junit.name}",
                "--", "tests", "-k", expression, "-q", "-p", "no:cacheprovider"]
        self._run_tests(ticket, self.workspace.tree.parent, change.diff, self.out, f"verification-{name}",
                        on_pod=self.pod_matches_docker(ticket), args=args)
        failed, _ = self._read(ticket, junit)
        fails_on_the_base = set(self.base_suite(ticket)["failed"])
        return OwnCheck(expression, tuple(test for test in sorted(failed) if test not in fails_on_the_base))

    def ci(self, ticket: Ticket, change: Change) -> Optional[CiRun]:
        """The repo's CI on this change; None when this checker was given no CI to run."""
        return self._ci.ci(ticket, change) if self._ci is not None else None

    def test_list(self, check: CheckResult) -> TestList:
        return test_list(check.junit)

    # ----------------------------------------------------------------------------------------- before the round

    def preflight(self, ticket: Ticket) -> None:
        """Before any pod work, the test image and the dependencies volume must exist here. S19 lost both to a
        Docker restart and read the failure as red tests. (`docker image ls -q`, not `inspect`: on this Docker
        Desktop inspect-by-name says "No such image" for an image `docker run` uses fine.)"""
        volume = self._volume(ticket)
        needed = ((f"image {IMAGE}", ["docker", "image", "ls", "-q", IMAGE]),
                  (f"volume {volume}", ["docker", "volume", "ls", "-q", "--filter", f"name=^{volume}$"]))
        for what, command in needed:
            if not subprocess.run(command, capture_output=True, text=True).stdout.strip():
                raise DockerError(f"preflight: docker {what} is missing. Rebuild it before starting the pod work.")

    def base_suite(self, ticket: Ticket) -> dict:
        """The suite's result on the bare base, kept per base commit and suite: {"failed": [...], "run": n, ...}.
        The first call for a base makes a checkout of it, installs the test dependencies into a docker volume
        with the factory's prep-deps, and runs the suite there."""
        home = self.runs / "base" / ticket.base[:12]
        kept = home / f"base-suite-{ticket.suite}.json"
        if kept.exists():
            return json.loads(kept.read_text())

        tree = home / "work" / ticket.repo
        if not tree.exists():
            tree.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "-C", str(self.workspace.repo), "worktree", "add", "--detach", "-q", str(tree),
                            ticket.base], check=True, capture_output=True, text=True)
        self._install_dependencies(ticket, home, tree)

        result = self._whole_suite(ticket, tree.parent, "", home, "base", on_pod=False)      # the reference is docker's
        if result["crashed"]:
            raise DockerError(f"the base suite produced no results, see {home}/suite-base.log")
        kept.write_text(json.dumps(result, indent=1))
        return result

    def _install_dependencies(self, ticket: Ticket, home: Path, tree: Path) -> None:
        """The repo's test dependencies, into this base's docker volume, once. A failed install leaves no volume."""
        volume, snapshot = self._volume(ticket), factory_code.snapshot(ticket)
        if subprocess.run(["docker", "volume", "inspect", volume], capture_output=True, text=True).returncode == 0:
            return
        install_and_list = (f"python /loop/bin/prep-deps {ticket.repo} && for v in /deps/{ticket.repo}/*; do "
                            "echo \"== $v\"; $v/bin/pip freeze; done")
        # An editable install (`-e .[dev]`) writes its egg-info into the repo, as the factory's
        # prep does into /work; every other install reads it only (12-01).
        profile = json.loads((snapshot / "profiles.json").read_text())[ticket.repo]
        editable = any("-e" in suite["install"] for suite in profile["suites"])
        ran = subprocess.run(["docker", "run", "--rm",
                              "-v", f"{tree.parent}:/work" + ("" if editable else ":ro"),
                              *self._private_deps(ticket, tree),
                              "-v", f"{volume}:/deps",
                              "-v", "lab003-pipcache:/pipcache",
                              "-v", f"{snapshot / 'profiles.json'}:/loop/profiles.json:ro",
                              "-v", f"{snapshot / 'image' / 'bin'}:/loop/bin:ro",
                              IMAGE, "sh", "-c", install_and_list], text=True, capture_output=True, timeout=1800)
        (home / "prep-deps.log").write_text(ran.stdout + ran.stderr)
        if ran.returncode:
            subprocess.run(["docker", "volume", "rm", "-f", volume], capture_output=True, text=True)
            raise DockerError(f"prep-deps failed, see {home / 'prep-deps.log'}")

    def _private_deps(self, ticket: Ticket, tree: Path) -> list[str]:
        """Private org repos the suite imports (the profile's `private`),
        cloned here at the ref the repo pins, for prep-deps to install from /pydeps, as the factory's runner does
        (runner.clone_private_deps). The clone comes from the sibling checkout, so no credential is needed.
        -> docker -v arguments; none for a suite with no private dependency, so one-repo tickets are unchanged."""
        return [arg for dep, dest in private_deps(ticket, tree, self.runs, Path(self.workspace.repo).parent)
                for arg in ("-v", f"{dest}:/pydeps/{dep}")]      # writable: its build writes egg-info, as the factory's

    # --------------------------------------------------------------------------------------------- running tests

    def _whole_suite(self, ticket: Ticket, work: Path, diff: str, out: Path, name: str, on_pod: bool) -> dict:
        junit = self._junit(out, f"{name}-{ticket.repo}-{ticket.suite}.xml")
        args = [ticket.repo, ticket.suite, "--junit", f"/out/junit/{junit.name}"]
        ran = self._run_tests(ticket, work, diff, out, f"suite-{name}", on_pod, args)
        failed, total = self._read(ticket, junit)
        return {"failed": sorted(failed), "run": total, "rc": ran["rc"], "s": ran["s"], "junit": str(junit),
                "crashed": not junit.exists(), "where": ran.get("where", "laptop")}

    def _run_tests(self, ticket: Ticket, work: Path, diff: str, out: Path, name: str, on_pod: bool, args: list) -> dict:
        """On the pod when it has earned that this session, else in docker. A pod run that did not start (exit
        125) or went wrong falls back to docker, and says so."""
        if on_pod:
            try:
                ran = self.on_pod(ticket, diff, args, out, name)
                if ran["rc"] != 125:
                    return ran
                note = "the pod test run did not start; using the laptop container"
            except Exception as error:
                note = f"the pod test run failed ({error.__class__.__name__}: {error}); using the laptop container"
            self.say(json.dumps({"note": note, "name": name}))
        return self.in_docker(ticket, work, args, out, name)

    def in_docker(self, ticket: Ticket, work: Path, args: list, out: Path, name: str) -> dict:
        """`work` holds the repo checkout with the change applied. It is copied inside, so the tests never write
        to it. No network, two CPUs, 4 GB."""
        snapshot = factory_code.snapshot(ticket)
        out.mkdir(parents=True, exist_ok=True)
        command = ["docker", "run", "--rm", "--network", "none", "--cpus", "2", "--memory", "4g",
                   "-v", f"{work}:/src:ro",
                   "-v", f"{self._volume(ticket)}:/deps:ro",
                   "-v", f"{snapshot / 'profiles.json'}:/loop/profiles.json:ro",
                   "-v", f"{snapshot / 'image' / 'bin'}:/loop/bin:ro",
                   "-v", f"{out}:/out",
                   IMAGE, "sh", "-c", RUN_IN_CONTAINER, "run-tests", *args]
        started = time.time()
        ran = subprocess.run(command, text=True, capture_output=True, timeout=3600)
        (out / f"{name}.log").write_text(ran.stdout + ran.stderr)
        if ran.returncode == 125 or DOCKER_BROKEN.search(ran.stderr or ""):
            said = (ran.stderr or "").strip()[:300]
            raise DockerError(f"docker could not run the tests (rc {ran.returncode}): {said}")
        return {"rc": ran.returncode, "s": round(time.time() - started, 1), "stdout": ran.stdout, "stderr": ran.stderr}

    def on_pod(self, ticket: Ticket, diff: str, args: list, out: Path, name: str) -> dict:
        """The same contract as in_docker, in a folder of its own on the pod that is removed afterwards.
        An empty diff runs the bare base."""
        gate_id = f"gate-{name}-{self.new_id()}".replace("/", "-")
        home = self.pod_home
        gate = f"{home}/gates/{gate_id}"
        out.mkdir(parents=True, exist_ok=True)

        # The junit report is written inside the gate's folder on the pod, and fetched under its own name here.
        args, junit = list(args), None
        if "--junit" in args:
            at = args.index("--junit")
            junit = Path(args[at + 1]).name
            args[at + 1] = f"{gate}/junit.xml"
        if "--" not in args:
            # The whole suite: the profile's own target, on more workers where the suite is one that runs on several.
            args += ["--", "tests", "-q", "-p", "no:cacheprovider"]
            if self._runs_on_several_workers(ticket):
                args += ["-n", self.pod_workers]

        # The change goes over as a file, and the gate's folder is made as the builder user.
        local = out / f"{gate_id}.diff"
        local.write_text(diff)
        self.pod.run(f"install -d -o builder -g builder {home}/gates {gate} {gate}/work")
        self.pod.push(local, f"{gate}/change.diff")
        local.unlink()

        command = self._pod_command(ticket, gate, args, with_the_change=bool(diff.strip()))
        started = time.time()
        ran = self.pod.run(command, check=False, timeout=1800)
        said_rc = re.search(r"RC=(\d+)", ran.stdout)
        rc = int(said_rc.group(1)) if said_rc else 125              # no answer: the run did not start
        log = self.pod.run(f"tail -c 200000 {gate}/log.txt", check=False).stdout
        (out / f"{name}.log").write_text(log)
        if junit:
            (out / "junit").mkdir(exist_ok=True)
            if self.pod.run(f"test -s {gate}/junit.xml && echo yes", check=False).stdout.strip() == "yes":
                self.pod.pull(f"{gate}/junit.xml", out / "junit" / junit)
        self.pod.run(f"rm -rf {gate}", check=False)
        return {"rc": rc, "s": round(time.time() - started, 1), "stdout": log, "stderr": ran.stderr, "where": "pod"}

    def _pod_command(self, ticket: Ticket, gate: str, args: list, with_the_change: bool) -> str:
        """A clean clone at the base, the change applied, then run-tests: all as the builder user. It ends by
        printing run-tests' exit code and touching the pod's heartbeat."""
        home, repo = self.pod_home, ticket.repo
        as_builder = f"runuser -u builder -- env HOME={home} USER=builder LOGNAME=builder"
        clone = f"{as_builder} git clone -q {home}/src/{repo}.git {gate}/work/{repo}"
        at_the_base = f"{as_builder} git -C {gate}/work/{repo} checkout -q --detach {ticket.base}"
        apply = f"{as_builder} git -C {gate}/work/{repo} apply --binary {gate}/change.diff && "
        if not with_the_change:
            apply = ""
        environment = (f"env -u PYTEST_PLUGINS LAB_WORK={gate}/work LAB_DEPS={home}/deps "
                       f"LAB_PROFILES={home}/tools/profiles.json "
                       f"PYTHONDONTWRITEBYTECODE=1 PATH={home}/tools:/usr/local/bin:/usr/bin:/bin")
        run_tests = f"{home}/tools/run-tests {' '.join(shlex.quote(arg) for arg in args)}"
        return (f"chown builder:builder {gate}/change.diff; {clone} && {at_the_base} && {apply}"
                f"cd {gate}/work && {as_builder} {environment} {run_tests} > {gate}/log.txt 2>&1; "
                f"echo RC=$?; touch /root/heartbeat")

    def pod_matches_docker(self, ticket: Ticket) -> bool:
        """True once the pod has shown, this session, that it runs the bare base suite with docker's result:
        the same failures and the same number of tests. Asked once per pod, base, suite and worker count; the
        answer is kept in <runs>/pod-gate.json."""
        if not self.use_pod:
            return False
        record_file = self.runs / "pod-gate.json"
        workers = self.pod_workers if self._runs_on_several_workers(ticket) else "1"
        key = f"{self.pod.ip}:{self.pod.port}:{ticket.base[:12]}:{ticket.suite}:n{workers}"
        with RECORD_LOCK:
            kept = json.loads(record_file.read_text()) if record_file.exists() else {}
        if key in kept:
            return kept[key]["ok"]
        # The comparison runs outside the lock: prepare-pod asks for several tickets at once (12-01).
        answer = self._compare_pod_with_docker(ticket)
        with RECORD_LOCK:
            record = json.loads(record_file.read_text()) if record_file.exists() else {}
            record[key] = answer
            record_file.write_text(json.dumps(record, indent=1))
        self.say(json.dumps({"pod_gate_check": answer}))
        return answer["ok"]

    def _compare_pod_with_docker(self, ticket: Ticket) -> dict:
        base = self.base_suite(ticket)
        home = self.runs / "base" / ticket.base[:12] / "pod-check"
        try:
            junit = self._junit(home, "pod-base.xml")
            args = [ticket.repo, ticket.suite, "--junit", "/out/junit/pod-base.xml"]
            ran = self.on_pod(ticket, "", args, home, "pod-base")
            failed, total = self._read(ticket, junit) if junit.exists() else (None, 0)
            same = failed is not None and sorted(failed) == sorted(base["failed"]) and total == base["run"]
            return {"ok": same,
                    "pod": {"failed": sorted(failed or []), "run": total, "s": ran["s"]},
                    "laptop": {"failed": base["failed"], "run": base["run"], "s": base.get("s")},
                    "at": time.time()}
        except Exception as error:
            return {"ok": False, "error": f"{error.__class__.__name__}: {error}", "at": time.time()}

    # --------------------------------------------------------------------------------------------------- helpers

    @staticmethod
    def _runs_on_several_workers(ticket: Ticket) -> bool:
        """True when the factory's own profile runs this suite with `-n`. Only such a suite has the parallel test
        plugin installed, on the pod as in the factory's image. A suite whose profile installs pytest alone has
        not: the pod was asked to run one with `-n 6` and refused every time ("unrecognized arguments: -n"; S40,
        S41, and 8 checks before)."""
        profile = json.loads((factory_code.snapshot(ticket) / "profiles.json").read_text())
        its_arguments = {suite["name"]: suite["pytest"] for suite in profile[ticket.repo]["suites"]}
        return "-n" in its_arguments.get(ticket.suite, [])

    def _next_name(self) -> str:
        self.count += 1
        return f"check-{self.count:02d}"

    @staticmethod
    def _junit(out: Path, name: str) -> Path:
        junit = Path(out) / "junit" / name
        junit.parent.mkdir(parents=True, exist_ok=True)
        junit.unlink(missing_ok=True)
        return junit

    @staticmethod
    def _read(ticket: Ticket, junit: Path) -> tuple[set, int]:
        """(the tests that failed, how many ran), read with the factory's own junit reader."""
        if not junit.exists():
            return set(), 0
        return factory_code.module(ticket, "gates").junit_failures(junit.read_text())

    @staticmethod
    def _volume(ticket: Ticket) -> str:
        return f"lab003-deps-{ticket.base[:12]}"


def private_deps(ticket: Ticket, tree: Path, runs: Path, checkouts: Path) -> list[tuple[str, Path]]:
    """Each private dependency of the repo's suites, cloned once into <runs>/pydeps/<dep>@<ref> from the sibling
    checkout (checkouts/<dep>) at the ref the repo's pyproject pins at `tree`. -> [(dep, its clone)]"""
    profile = json.loads((factory_code.snapshot(ticket) / "profiles.json").read_text())[ticket.repo]
    pinned_ref = factory_code.module(ticket, "runner").pinned_ref
    found = []
    for suite in profile["suites"]:
        for dep in suite.get("private", []):
            ref = pinned_ref(tree / suite["cwd"] / "pyproject.toml", dep) or "origin/HEAD"
            dest = Path(runs) / "pydeps" / f"{dep}@{ref.replace('/', '-')}"
            if not dest.exists():
                checkout = Path(checkouts) / dep
                subprocess.run(["git", "-C", str(checkout), "fetch", "-q", "--tags", "origin"], capture_output=True)
                subprocess.run(["git", "clone", "-q", str(checkout), str(dest)], check=True, capture_output=True)
                subprocess.run(["git", "-C", str(dest), "checkout", "-q", "--detach", ref], check=True,
                               capture_output=True)
            found.append((dep, dest))
    return found
