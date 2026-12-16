"""The Builder for real: sessions on the rented pod, reached over ssh.

    SshPod       three verbs on the pod: run a short command, push a folder, pull a folder
    PodBuilder   the Builder port: write each request's packet, send them, start them all at once, wait, fetch

Nothing on the pod depends on a connection staying up. A session is started detached (pod/run-packet.sh) and
writes out/done.json when it ends; the laptop only asks, every half minute, which ones have.
"""
from __future__ import annotations

import json
import shlex
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Optional, Sequence

from ...domain.records import SessionRequest, SessionResult, Ticket
from .pod_packet import PacketWriter
from .session_log import read_session

SSH_KEY = Path.home() / ".ssh" / "runpod_ed25519"
SSH_OPTIONS = ["-o", "StrictHostKeyChecking=accept-new", "-o", "UserKnownHostsFile=/dev/null", "-o", "LogLevel=ERROR",
               "-o", "ConnectTimeout=20", "-o", "ControlMaster=no", "-o", "BatchMode=yes"]


HEARTBEAT = "/root/heartbeat"        # the pod's self-stop reads this file's age (pod/self-stop.sh)


class PodError(RuntimeError):
    """The pod could not be reached, or refused a command that had to succeed."""


class SshPod:
    """A rented machine, reached as root over ssh and scp."""

    def __init__(self, ip: str, port: int, key: Path = SSH_KEY):
        self.ip, self.port = ip, int(port)
        self.options = ["-i", str(key), *SSH_OPTIONS]
        self.address = f"root@{ip}"

    @classmethod
    def from_session(cls, session_file: Path) -> "SshPod":
        """The pod's direct address for this session, as `prepare-pod` recorded it."""
        if not Path(session_file).exists():
            raise PodError(f"no pod session: {session_file} is not there "
                           f"(`python3 -m openfactory prepare-pod IP PORT TICKET --version V` records it)")
        saved = json.loads(Path(session_file).read_text())
        return cls(saved["ip"], saved["port"])

    def save_session(self, session_file: Path, **facts) -> None:
        """Record this pod's address for the session, where every later command looks for it, and any other fact
        of the session worth keeping beside it (which harness version it was prepared with)."""
        session = {"ip": self.ip, "port": self.port, "set_utc": time.strftime("%FT%TZ", time.gmtime()),
                   **{name: value for name, value in facts.items() if value}}
        Path(session_file).parent.mkdir(parents=True, exist_ok=True)
        Path(session_file).write_text(json.dumps(session))

    def run(self, command: str, check: bool = True, timeout: int = 300) -> subprocess.CompletedProcess:
        """One short command. ssh's own failure (exit 255) means the command did not run, so it is tried again,
        up to four times, waiting longer each time."""
        # Every command is also a heartbeat: the pod's self-stop sees the laptop is still there.
        ssh = ["ssh", *self.options, "-p", str(self.port), self.address, f"touch {HEARTBEAT} 2>/dev/null; {command}"]
        for attempt in range(4):
            done = subprocess.run(ssh, text=True, capture_output=True, timeout=timeout)
            if done.returncode != 255:
                break
            time.sleep(5 * (attempt + 1))
        if check and done.returncode:
            raise PodError(f"pod command failed ({done.returncode}): {command}\n{done.stdout}{done.stderr}")
        return done

    def start(self, command: str) -> None:
        """Leave a command running on the pod. Its ssh connection can stay open on the command's output for as
        long as it runs (session-up.sh's does), so nothing waits for it."""
        subprocess.Popen(["ssh", *self.options, "-p", str(self.port), self.address, command],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def push(self, src: Path, dest: str) -> None:
        subprocess.run(["scp", *self.options, "-P", str(self.port), "-r", str(src), f"{self.address}:{dest}"],
                       check=True, capture_output=True, timeout=1800)

    def pull(self, src: str, dest: Path) -> None:
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["scp", *self.options, "-P", str(self.port), "-r", f"{self.address}:{src}", str(dest)],
                       check=True, capture_output=True, timeout=1800)


class Beating:
    """A heartbeat to the pod once a minute for as long as a step runs on this machine and sends the pod nothing:
    a verdict, a plan. It beats from this process, so it stops when the laptop does, which is the point."""

    def __init__(self, pod, every_s: float = 60):
        self.pod, self.every_s, self.done = pod, every_s, threading.Event()

    def __enter__(self):
        if self.pod is not None:
            threading.Thread(target=self.beat, daemon=True).start()
        return self

    def __exit__(self, *error):
        self.done.set()

    def beat(self) -> None:
        while not self.done.wait(self.every_s):
            try:
                self.pod.run("true", check=False, timeout=30)
            except Exception:
                pass                                    # a pod that does not answer is its own self-stop's business


class PodBuilder:
    """The Builder port over a pod: send each session's packet, start them together, wait, fetch what came back.

    On the pod a session lives in <home>/runs/<session id>/; here, in <run>/parts/<name>/, with the packet that
    was sent (packet/) beside what came back (out/)."""

    POLL_S = 30                 # how often the pod is asked which sessions are done
    SNAPSHOT_S = 300            # how often a running session's work so far is copied back
    SLACK_S = 600               # waited beyond the longest session's own timeout before giving up

    def __init__(self, pod, packets: PacketWriter, ticket: Ticket, run: Path, run_name: str, resume: bool = False,
                 traceparent: Callable[[], str] = lambda: "", sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.time, say: Callable[[str], None] = print):
        self.pod, self.packets, self.ticket = pod, packets, ticket
        self.resume, self.traceparent = resume, traceparent
        self.parts, self.run_name = Path(run) / "parts", run_name
        self.sleep, self.clock, self.say = sleep, clock, say
        self.home = packets.config.home

    def run(self, requests: Sequence[SessionRequest]) -> dict[str, SessionResult]:
        already_there = self.already_on_pod(requests) if self.resume else set()
        to_start = [request for request in requests if request.id not in already_there]

        # Every packet is written here, as the record of what was asked. Only the new ones are sent.
        for request in requests:
            packet = self.packets.write(request, self.ticket, self.folder(request.id) / "packet", self.traceparent())
            if request.id not in already_there:
                self.pod.run(f"rm -rf /root/packets/{request.id}")
                self.pod.push(packet, f"/root/packets/{request.id}")

        started = self.clock()
        if to_start:
            start_all = " ; ".join(f"/root/kit/run-packet.sh {shlex.quote(request.id)}" for request in to_start)
            self.say(self.pod.run(start_all).stdout.strip())

        longest = max(request.limits.timeout_s for request in requests)
        self.wait([request.id for request in requests], started, at_most_s=longest + self.SLACK_S)
        return {request.id: self.fetch(request.id) for request in requests}

    def already_on_pod(self, requests: Sequence[SessionRequest]) -> set[str]:
        """A round picked up again: a session the pod already has is waited for and fetched, never started twice
        (run-packet.sh refuses a run id it has seen, on purpose)."""
        ask = " ; ".join(f"test -e {self.home}/runs/{request.id} && echo HAVE {request.id}" for request in requests)
        have = named_after("HAVE", self.pod.run(ask, check=False).stdout)
        if have:
            self.say(f"  already on the pod, not started again: {sorted(have)}")
        return have

    def folder(self, session_id: str) -> Path:
        """parts/<name>, where the name is the session's id without the run's name: "a", "repair", "subverify-b"."""
        return self.parts / session_id.removeprefix(self.run_name + "-")

    def wait(self, ids: list[str], started: float, at_most_s: float) -> None:
        """Ask every thirty seconds which sessions have written done.json, until all have or time is up. Each
        ask also touches the pod's heartbeat file, which its watchdog reads."""
        waiting_on, last_snapshot = set(ids), self.clock()
        while waiting_on and self.clock() < started + at_most_s:
            self.sleep(self.POLL_S)
            ask = " ; ".join(f"test -f {self.home}/runs/{session_id}/out/done.json && echo DONE {session_id}"
                             for session_id in sorted(waiting_on))
            waiting_on -= named_after("DONE", self.pod.run("touch /root/heartbeat ; " + ask, check=False).stdout)
            self.say(f"  {round(self.clock() - started)}s: waiting on {sorted(waiting_on) or 'nothing'}")

            if waiting_on and self.clock() - last_snapshot > self.SNAPSHOT_S:
                last_snapshot = self.clock()
                for session_id in sorted(waiting_on):
                    self.snapshot(session_id)

    def snapshot(self, session_id: str) -> None:
        """A pod can vanish mid-run and take a session's work with it (session 2), so a copy comes back every
        five minutes. A snapshot that fails must never break the wait."""
        root = f"{self.home}/runs/{session_id}"
        many = self.ticket.multi
        diffs = []
        for r in self.ticket.repos:     # 12-01: every repo, each with its name in front of its paths when several
            git = f"runuser -u builder -- git -C work/{r.repo}"
            prefix = f" --no-renames --src-prefix=a/{r.repo}/ --dst-prefix=b/{r.repo}/" if many else ""
            diffs.append(f"{git} add -A -N && {git} diff --binary{prefix} >> out/partial.diff; {git} reset -q")
        self.pod.run(f"cd {root} && : > out/partial.diff && " + "; ".join(diffs) +
                     "; cp work/TODO.md out/TODO.partial.md 2>/dev/null; true", check=False)
        partial = self.folder(session_id) / "out.partial"
        try:
            shutil.rmtree(partial, ignore_errors=True)
            self.pod.pull(f"{root}/out", partial)
        except Exception as error:
            self.say(f"  snapshot of {session_id} failed: {error}")

    def fetch(self, session_id: str) -> SessionResult:
        """Copy the session's out/ folder back and read it into a SessionResult."""
        out = self.folder(session_id) / "out"
        shutil.rmtree(out, ignore_errors=True)
        self.pod.pull(f"{self.home}/runs/{session_id}/out", out)
        return read_session(out, session_id)


def named_after(word: str, said: str) -> set[str]:
    """The pod answers one line per session: "DONE <id>" or "HAVE <id>". -> the ids."""
    lines = [line.split() for line in said.splitlines() if line.startswith(word + " ")]
    return {words[1] for words in lines if len(words) > 1}
