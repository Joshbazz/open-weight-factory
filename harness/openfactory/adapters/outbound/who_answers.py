"""Who answers a session that the `claude` command runs on this machine: the judge's, or the planner's.

The session is the same either way: the same prompt, the same permissions, the same tools, the same schema for
the answer, the same log. What differs is the model the command talks to, and that is all this file holds:

    ClaudeModel    Anthropic's own model, as the command reaches it by itself. What it says a session cost is the
                   imputed price of that session.
    PodModel       the open-weight model on the rented pod. The pod's server speaks the same protocol as
                   Anthropic's (it is how Claude Code was the builder's agent program before dsh), so the command
                   is pointed at it through an ssh tunnel that is open only while the session runs. The session,
                   its files and its test runs stay on this machine; the prompt and the files the model reads
                   cross to the pod's server, the judge's holdout checks among them (Josh, 2026-11-27: allowed).
                   A session costs nothing but the pod's time, which is counted where the pod is.

Each gives `name`, `model`, `priced`, `flags` (what to add to the command line) and `reached()`: a context that
holds for as long as the model can be asked and yields what to add to the command's environment.

To add another (a hosted open-weight endpoint, say): one more class here and one line in bootstrap.MODELS.
"""
from __future__ import annotations

import socket
import subprocess
import time
from contextlib import contextmanager

from ...domain.records import SERVED_AS
from .pod_ssh import PodError

SERVER_PORT = 9931          # where pod/serve-*.sh listens, on the pod's own loopback
LOCAL_PORT = 19931          # where the tunnel's near end listens here


class ClaudeModel:
    name, priced, flags = "claude", True, ()

    def __init__(self, model: str = "claude-opus-5-5"):
        self.model = model

    @contextmanager
    def reached(self):
        yield {}


class PodModel:
    name, priced = "open-weight", False
    # The command asks for reasoning effort "high" unless told otherwise, and the pod's server refuses it (S42's
    # first try: "400 Unexpected reasoning effort high. Supported types are xhigh, medium, and low"). Medium is
    # what the builder's sessions on the same server ran at. Which efforts a model takes is the model's own fact
    # (models/<name>.json, "claude_effort"): Qwen4 has no medium.

    def __init__(self, pod, model: str = SERVED_AS, local_port: int = LOCAL_PORT,
                 open_tunnel=None, listening=None, effort: str = "medium"):
        self.pod, self.model, self.local_port = pod, model, local_port
        self.flags = ("--effort", effort)
        self.open_tunnel = open_tunnel or self.ssh_tunnel
        self.listening = listening or port_is_open

    @contextmanager
    def reached(self):
        """The tunnel is opened, waited for, and closed again whatever the session did."""
        tunnel = self.open_tunnel()
        try:
            self.wait_for_it(tunnel)
            yield self.environment()
        finally:
            tunnel.terminate()

    def ssh_tunnel(self):
        forward = f"127.0.0.1:{self.local_port}:127.0.0.1:{SERVER_PORT}"
        command = ["ssh", *self.pod.options, "-o", "ExitOnForwardFailure=yes", "-N", "-L", forward,
                   "-p", str(self.pod.port), self.pod.address]
        return subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)

    def wait_for_it(self, tunnel, at_most_s: float = 30) -> None:
        until = time.time() + at_most_s
        while not self.listening(self.local_port):
            if tunnel.poll() is not None or time.time() > until:
                raise PodError(f"no tunnel to the pod's model server on port {self.local_port}: is the pod up, "
                               f"and is another session holding the port?")
            time.sleep(0.5)

    def environment(self) -> dict:
        """What points the command at the pod's server and at nothing else. The same settings pod/agent.sh gave
        Claude Code when it was the builder's agent program."""
        every_model_name = ("ANTHROPIC_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL",
                            "ANTHROPIC_DEFAULT_HAIKU_MODEL", "ANTHROPIC_SMALL_FAST_MODEL")
        return {"ANTHROPIC_BASE_URL": f"http://127.0.0.1:{self.local_port}",
                "ANTHROPIC_AUTH_TOKEN": "lab-local",
                "ANTHROPIC_API_KEY": "",
                **{name: self.model for name in every_model_name},
                "ENABLE_TOOL_SEARCH": "false",
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
                "DISABLE_TELEMETRY": "1",
                "DISABLE_ERROR_REPORTING": "1"}


def port_is_open(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", port)) == 0
