"""The lab's evidence on disk: runs/records/ (one folder per session, and ledger.jsonl) and runs/sessions/.

It answers the audit's questions about files and git history, hashes what a ledger entry names, keeps a session's
clock, and copies a round's output into the session's record folder.
"""
from __future__ import annotations

import base64
import datetime as dt
import fcntl
import gzip
import hashlib
import json
import platform
import re
import shutil
import subprocess
import tarfile
import time
from pathlib import Path
from zoneinfo import ZoneInfo

from ...domain.records import EngineOnPod
from .agent_programs import DSH, AgentProgram
from .engines import VLLM

HARNESS_DIR = Path(__file__).resolve().parents[3]
SMALL = (".json", ".jsonl", ".diff", ".md")                 # the files of out/ unpacked for reading and grep
PER_SESSION = ("done.json", "stopped.json", "nudges.jsonl", "nudge.json", "loop.json", "json-resumes.jsonl",
               "grace.json", "status.txt", "change.diff", "delta.diff", "builder.jsonl", "REVIEW_FINDINGS.json")

def pod_info_command(engine: EngineOnPod, agent: AgentProgram = DSH) -> str:
    """One command on the pod: write what the machine is to pod-info.txt, then pack it with the metrics and the
    logs, the inference engine's among them."""
    what_the_machine_is = "; ".join([
        "echo '== nvidia-smi -q'", "nvidia-smi -q | head -80",
        "echo '== lscpu'", "lscpu | head -25",
        "echo '== free -m'", "free -m",
        "echo '== df -h'", "df -h / /root /home/builder 2>/dev/null",
        "echo '== versions'",
        engine.versions,
        agent.version,
        "uname -a",
        "echo '== kit sha256'", "sha256sum /root/kit/*.sh /root/kit/*.py /root/kit/tools/* 2>/dev/null",
        *agent.settings_shown,
        "echo '== lab.env'", "cat /root/lab-env/lab.env 2>/dev/null",
        "echo '== uptime'", "uptime"])
    in_root = lambda file: file.removeprefix("/root/")
    packed = ["metrics", in_root(engine.log) + ".gz", "session-up.log", "watchdog.log", "pod-info.txt"]
    if engine.install_log:
        packed.append(in_root(engine.install_log))
    pack_it = (f"gzip -kf {engine.log}; "
               f"tar czf /root/s-pod.tgz {' '.join(packed)} "
               "2>/dev/null; ls -la /root/s-pod.tgz")
    return "cd /root && { " + what_the_machine_is + "; } > /root/pod-info.txt 2>&1; " + pack_it


class EvidenceFolder:
    def __init__(self, repo: Path = HARNESS_DIR.parent, ops_repo: Path = None, engine: EngineOnPod = VLLM,
                 agent: AgentProgram = DSH):
        self.engine = engine                                # whose logs a session's pod bundle collects
        self.agent = agent                                  # whose event log is kept with each session
        self.repo = Path(repo)                              # this repo: harness/, tickets/, runs/
        self.records = self.repo / "runs" / "records"
        self.ops_repo = Path(ops_repo) if ops_repo else None       # the repo tickets are built in
        self._history: dict[tuple, set] = {}

    # ------------------------------------------------------------------------------------------- the ledger

    def root(self) -> str:
        """The main checkout, which the ledger's paths name: the same as self.repo except from a git worktree."""
        return str(self._main_root())

    def entries(self) -> list[dict]:
        lines = (self.records / "ledger.jsonl").read_text().splitlines()
        return [json.loads(line) for line in lines if line.strip()]

    def append(self, entry: dict) -> None:
        with open(self.records / "ledger.jsonl", "a") as ledger:
            ledger.write(json.dumps(entry, sort_keys=True) + "\n")

    def moved(self) -> dict[str, str]:
        """Where each path from before the 2026-11-24 restructure is now."""
        table = json.loads((self.records / "moved.json").read_text())
        return {old: new for old, new in table.items() if not old.startswith("_")}

    def record_folders(self) -> list[str]:
        return sorted(folder.name for folder in self.records.iterdir() if folder.is_dir())

    def sessions(self) -> list[str]:
        """The sessions written up in runs/sessions/: "71-S40.md" -> "S40"."""
        written_up = sorted((self.repo / "runs" / "sessions").glob("*-S*.md"))
        return [re.sub(r"^\d+-|\.md$", "", file.name) for file in written_up]

    def describe(self, path: str) -> dict:
        """A file or folder as a ledger entry names it: its path from the repo root, its size and its sha256.
        A folder's hash covers every file in it, by name and content."""
        found = Path(path).expanduser().resolve()
        named = str(found.relative_to(self.repo)) if self.repo in found.parents else str(found)
        if not found.exists():
            return {"path": named, "missing": True}
        if found.is_dir():
            files = sorted(file for file in found.rglob("*") if file.is_file())
            tree = hashlib.sha256()
            for file in files:
                tree.update(str(file.relative_to(found)).encode())
                tree.update(hashlib.sha256(file.read_bytes()).digest())
            return {"path": named, "dir": True, "files": len(files), "sha256_tree": tree.hexdigest()}
        return {"path": named,
                "bytes": found.stat().st_size,
                "sha256": hashlib.sha256(found.read_bytes()).hexdigest()}

    def commits(self) -> dict:
        uncommitted = self._said("git", "status", "--porcelain", "--", "harness", "tickets", cwd=self.repo)
        return {self.repo.name: self._said("git", "rev-parse", "HEAD", cwd=self.repo),
                f"{self.repo.name}_dirty": bool(uncommitted),
                **self._built_in()}

    def _built_in(self) -> dict:
        """The head of the repo tickets are built in, under its own name. Nothing when no repo was given."""
        if self.ops_repo is None:
            return {}
        return {f"{self.ops_repo.name}_origin_main": self._said("git", "rev-parse", "origin/main", cwd=self.ops_repo)}

    def tools(self) -> dict:
        return {"os": platform.platform(),
                "python": platform.python_version(),
                "git": self._said("git", "--version"),
                "claude": self._said("claude", "--version"),
                "docker": self._said("docker", "--version")}

    @staticmethod
    def now() -> dict:
        now = dt.datetime.now(dt.timezone.utc)
        eastern = now.astimezone(ZoneInfo("America/New_York"))
        return {"epoch": now.timestamp(),
                "utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "et": eastern.strftime("%Y-%m-%d %I:%M:%S %p ET")}

    # --------------------------------------------------------------------------- what the audit asks about files

    def _path(self, path: str) -> Path:
        return Path(path) if path.startswith("/") else self.repo / path

    def is_dir(self, path: str) -> bool:
        return self._path(path).is_dir()

    def exists(self, path: str) -> bool:
        return self._path(path).exists()

    def sha256(self, path: str) -> str:
        return hashlib.sha256(self._path(path).read_bytes()).hexdigest()

    def in_history(self, paths: list[str], sha256: str) -> bool:
        """Did any commit hold a file with this hash at any of these paths? Every version of each path is hashed
        once and remembered."""
        key = tuple(paths)
        if key not in self._history:
            git = ["git", "-C", str(self.repo)]
            seen = set()
            for path in map(self._in_git, paths):
                log = subprocess.run([*git, "log", "--format=%H", "--", path], capture_output=True, text=True)
                commits = log.stdout.split()
                for commit in commits:
                    as_it_was = subprocess.run([*git, "show", f"{commit}:{path}"], capture_output=True).stdout
                    seen.add(hashlib.sha256(as_it_was).hexdigest())
            self._history[key] = seen
        return sha256 in self._history[key]

    def _in_git(self, path: str) -> str:
        """A ledger path as git reads it here. The ledger names files by absolute path in the main checkout; from a
        git worktree those paths are outside the tree and git refuses them, so they are made relative (12-01)."""
        if not path.startswith("/"):
            return path
        for root in (self.repo.resolve(), self._main_root()):
            if Path(path).is_relative_to(root):
                return str(Path(path).relative_to(root))
        return path

    def _main_root(self) -> Path:
        common = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "--path-format=absolute",
                                 "--git-common-dir"], capture_output=True, text=True).stdout.strip()
        return Path(common).parent if common else Path(self.repo)

    # ------------------------------------------------------------------------------------- a session's clock

    def clock(self, record: str) -> dict:
        file = self.records / record / "clock.json"
        return json.loads(file.read_text()) if file.exists() else {}

    def stamp(self, record: str, key: str, ticket_id: str = None, **facts) -> None:
        """Write now under `key` in the session's clock: for the session (setup_start) or for one ticket's round
        (round_start, round_end). Under a lock: two rounds stamp one file in a two-up session."""
        file = self.records / record / "clock.json"
        file.parent.mkdir(parents=True, exist_ok=True)
        with open(str(file) + ".lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            clock = json.loads(file.read_text()) if file.exists() else {}
            where = clock.setdefault("rounds", {}).setdefault(ticket_id, {}) if ticket_id else clock
            where[key] = time.time()
            clock.update(facts)
            file.write_text(json.dumps(clock, indent=1))

    # --------------------------------------------------------------------------------- collecting a session

    def keep_pod_bundle(self, record: str, pod) -> bool:
        """The pod's half: GPU and server metrics, the server log, the setup log, and what the machine is. False,
        and nothing kept, when the pod no longer answers."""
        dest = self.records / record / "pod"
        dest.mkdir(parents=True, exist_ok=True)
        made = pod.run(pod_info_command(self.engine, self.agent), check=False, timeout=300)
        if made.returncode or "s-pod.tgz" not in made.stdout:
            return False
        pod.pull("/root/s-pod.tgz", dest / "s-pod.tgz")
        with tarfile.open(dest / "s-pod.tgz") as bundle:
            bundle.extractall(dest, filter="data")
        (dest / "s-pod.tgz").unlink()
        return True

    def keep_run(self, record: str, ticket_id: str, run_folder: str) -> list[str]:
        """The whole run folder but its work trees as one archive, and its small files unpacked for reading.
        -> every file kept, from the record folder."""
        run, home = Path(run_folder), self.records / record
        archive_file = home / f"run-{ticket_id}-{run.name}.tgz"
        readable = home / f"{ticket_id}-{run.name}"
        readable.mkdir(parents=True, exist_ok=True)

        def without_work_trees(item):
            return None if item.name.startswith("./work") or item.name.endswith(".tmp") else item

        with tarfile.open(archive_file, "w:gz") as archive:
            archive.add(run, arcname=".", filter=without_work_trees)

        # The round's own records, readable as they are. The verifier's logs are kept compressed: they can hold
        # the holdout checks, and the readable copy must not.
        for file in sorted((run / "out").glob("*")):
            is_small_record = file.is_file() and file.suffix in SMALL
            if is_small_record and not file.name.startswith("verifier") and file.name != "spans.jsonl":
                shutil.copy(file, readable / file.name)
        for log in sorted((run / "out").glob("verifier*.jsonl")):
            (readable / f"{log.name}.gz").write_bytes(gzip.compress(log.read_bytes()))

        # Each session: what it sent back, its event log compressed, and the prompt it was given.
        for part in sorted(folder for folder in (run / "parts").glob("*") if folder.is_dir()):
            keep = readable / "parts" / part.name
            keep.mkdir(parents=True, exist_ok=True)
            for name in PER_SESSION:
                if (part / "out" / name).is_file():
                    shutil.copy(part / "out" / name, keep / name)
            events = part / "out" / self.agent.events_file if self.agent.events_file else None
            if events is not None and events.is_file():
                (keep / f"{events.name}.gz").write_bytes(gzip.compress(events.read_bytes()))
            for name, kept_as in (("prompt.md", "prompt.md"), ("meta.json", "packet-meta.json")):
                if (part / "packet" / name).is_file():
                    shutil.copy(part / "packet" / name, keep / kept_as)

        kept = [archive_file, *readable.rglob("*")]
        return sorted(str(file.relative_to(home)) for file in kept if file.is_file())

    def holdout_text_in(self, record: str, ticket_id: str, run_folder: str) -> list[str]:
        """Files of the readable copy that carry holdout text. There should be none."""
        home = self.records / record
        readable = home / f"{ticket_id}-{Path(run_folder).name}"
        return sorted(str(file.relative_to(home)) for file in readable.rglob("*")
                      if file.is_file() and file.suffix != ".gz" and b"HOLDOUT CHECKS" in file.read_bytes())

    # ------------------------------------------------------------------------------------- reading the pod

    def pod_sessions(self, pod, run_name: str):
        """Each session's figures, counted on the pod by pod/podstat.py: steps, tokens, reads, edits, tests, time.
        The script is sent with the command, so the pod always runs this repo's version of it."""
        script = base64.b64encode((HARNESS_DIR / "pod" / "podstat.py").read_bytes()).decode()
        count = f"python3 /root/podstat.py {run_name} {self.engine.log} {self.agent.events_file or '-'}"
        asked = pod.run(f"echo {script} | base64 -d > /root/podstat.py; {count}", check=False)
        try:
            return json.loads(asked.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {"unreadable": (asked.stdout + asked.stderr)[-400:]}

    @staticmethod
    def _said(*command, cwd=None) -> str:
        """A command's output, or a word on why there is none: a missing tool is recorded, not fatal."""
        try:
            return subprocess.run(command, cwd=cwd, text=True, capture_output=True, timeout=20).stdout.strip()
        except Exception as error:
            return f"unavailable: {error.__class__.__name__}"
