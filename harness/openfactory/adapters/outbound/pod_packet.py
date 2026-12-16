"""The packet: one SessionRequest as the folder the pod's agent program is started from.

    prompt.md       the agent program's own builder prompt, with the request's instructions set into it
    settings.json   the factory's builder permissions, with paths moved under the session's folder on the pod
    ticket.md       the ticket
    meta.json       the limits the pod's watchdog enforces, and which model and agent program to use
    start.diff      the change so far, when the session does not start from the base

Sending the folder and waiting for the session is the pod builder's job (pod_ssh.py).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from ...domain.records import SERVED_AS, SessionRequest, Ticket
from . import factory_code
from .agent_programs import agent_named

HARNESS_DIR = Path(__file__).resolve().parents[3]
# A factory's prompt may send its reader to a reference checkout under /ref, which no pod or review folder has.
REFERENCE_LINE = re.compile(r"In /ref/[\w.-]+ read docs/index\.md and the passport in docs/repos/ "
                            r"for each write repo\. ")


@dataclass(frozen=True)
class PodConfig:
    """How sessions run on the pod. Fixed for a harness version."""
    agent: str = "dsh"                      # the agent program, by name: see agent_programs.py
    profile: str = "qwen"                   # the tool and prompt profile
    model_alias: str = SERVED_AS            # the name the model server answers to, whichever model it serves
    home: str = "/home/builder"
    tools: tuple[str, ...] = ("Bash", "Read", "Edit", "Write", "Grep", "Glob")
    bash_allowed: tuple[str, ...] = ("cat", "grep", "rg", "sed -n")
    warn_at: float = 0.75                   # the session is told its time is short at this share of the timeout
    grace_s: int = 150
    reasoning: str = ""                     # "" leaves the server's default; "off" or an effort is sent as a marker
    review_reasoning: str = ""              # the same, for reviewers


class PacketWriter:
    def __init__(self, config: PodConfig = PodConfig(), harness: Path = HARNESS_DIR):
        self.config, self.harness = config, harness

    def write(self, request: SessionRequest, ticket: Ticket, dest: Path, traceparent: str = "") -> Path:
        root = f"{self.config.home}/runs/{request.id}"       # the session's folder on the pod
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "prompt.md").write_text(self.prompt(request, ticket, root))
        (dest / "settings.json").write_text(json.dumps(self.settings(ticket, root), indent=1))
        (dest / "ticket.md").write_text(ticket.text)
        if request.start_diff.strip():
            (dest / "start.diff").write_text(request.start_diff)
        meta = self.meta(request, ticket)
        if traceparent:
            # Which trace this session belongs to, for whoever reads the pod's logs.
            meta["traceparent"] = traceparent
        (dest / "meta.json").write_text(json.dumps(meta))
        refuse_holdouts(dest)
        return dest

    def prompt(self, request: SessionRequest, ticket: Ticket, root: str) -> str:
        """A reviewer's instructions are its whole prompt. Every other session gets the agent program's builder
        prompt, with the request's instructions set into it."""
        if request.role == "review":
            effort = self.config.review_reasoning
            marker = f"<!-- LAB-REASONING: {effort} -->\n" if effort not in ("", "off") else ""
            return marker + request.instructions.replace("{root}", root)

        template = (self.harness / "prompts" / agent_named(self.config.agent).builder_prompt).read_text()
        instructions = under_root(request.instructions, root).strip()
        marker = f"<!-- LAB-REASONING: {self.config.reasoning} -->\n" if self.config.reasoning else ""
        filled = (template.replace("{ticket_key}", ticket.id)
                  .replace("{root}", root)
                  .replace("{repo}", ticket.repo)
                  .replace("{suite_list}", self.suite_list(ticket))
                  .replace("{retry_block}", f"\n{instructions}\n" if instructions else ""))
        if ticket.multi:            # 12-01: the builder prompts name one repo; this note names the rest
            repo_list = "\n".join(f"  - {root}/work/{r.repo}" for r in ticket.repos)
            filled += (self.harness / "prompts" / "builder.repos.md").read_text().replace("{repo_list}", repo_list)
        return marker + filled

    def suite_list(self, ticket: Ticket) -> str:
        """Every test suite of the repo, as the factory's own runner lists them."""
        profiles = json.loads((self.factory(ticket) / "profiles.json").read_text())
        one = lambda repo, suite: (f"  - `run-tests {repo} {suite['name']}` "
                                   f"(cwd {suite['cwd']}; default: pytest {' '.join(suite['pytest'])})")
        return "\n".join(one(r.repo, suite) for r in ticket.repos
                         for suite in profiles.get(r.repo, {}).get("suites", []))

    def settings(self, ticket: Ticket, root: str) -> dict:
        """The factory's builder settings, with its hooks dropped and its container paths moved under `root`."""
        settings = json.loads((self.factory(ticket) / "image" / "settings" / "builder.json").read_text())
        settings.pop("hooks", None)

        # A rule such as "Read(//work/**)" names a container path; on the pod it sits under the session's folder.
        move = lambda rule: re.sub(r"\(//(ticket|review|work)", lambda m: f"(/{root}/{m.group(1)}", rule)
        permissions = settings["permissions"]
        permissions["additionalDirectories"] = [f"{root}{d}" for d in permissions.get("additionalDirectories", [])]
        permissions["allow"] = [move(rule) for rule in permissions["allow"]]
        permissions["deny"] = [move(rule) for rule in permissions["deny"]]

        if self.config.profile == "qwen":
            permissions["allow"] += ["Grep", "Glob"] + [f"Bash({c}*)" for c in self.config.bash_allowed]
            loop_guard = {"type": "command", "timeout": 10,
                          "command": f"python3 {self.config.home}/tools/loop-guard.py"}
            settings["hooks"] = {"PreToolUse": [{"matcher": "*", "hooks": [loop_guard]}]}
        return settings

    def meta(self, request: SessionRequest, ticket: Ticket) -> dict:
        """What the pod's session runner and watchdog read: who, on what, with which limits."""
        config, limits = self.config, request.limits
        meta = {"id": request.id,
                "ticket": ticket.id,
                "base": ticket.base,
                "model": config.model_alias,
                "timeout_s": limits.timeout_s,
                "first_edit_s": limits.first_edit_s,
                "read_budget": limits.read_budget,
                "nudge_s": limits.nudge_s,
                "stall_tokens": limits.stall_tokens,
                "has_start_diff": bool(request.start_diff.strip()),
                "warn_s": round(config.warn_at * limits.timeout_s),
                "grace_s": config.grace_s,
                "profile": config.profile,
                "tools": list(config.tools) if config.profile == "qwen" else None,
                "harness": config.agent}
        if request.role in ("review", "repair"):
            meta["role"] = request.role
        if ticket.multi:            # 12-01: pod/repos.sh reads it; a one-repo packet has none, as before
            meta["repos"] = [[r.repo, r.base] for r in ticket.repos]
        if limits.force_write:          # only when set, so every earlier packet is the same bytes
            meta["force_write"] = True
        return meta

    def factory(self, ticket: Ticket) -> Path:
        """The unmodified copy of the factory's own code at this ticket's base commit, or the kit for a ticket
        that has none."""
        return factory_code.snapshot(ticket, self.harness)


def under_root(text: str, root: str) -> str:
    """The factory's prompts name container paths (/work, /ticket, /review). On the pod they sit under `root`."""
    text = REFERENCE_LINE.sub("", text)
    for path in ("/ticket", "/review", "/work"):
        # The path as a word of its own: not part of a longer path, and followed by a separator or the end.
        as_a_word = r"(?<![\w/.])" + re.escape(path) + r"(?=[/ :.,)`\n]|$)"
        text = re.sub(as_a_word, lambda _match, path=path: f"{root}{path}", text)
    return text


def refuse_holdouts(packet: Path) -> None:
    """The holdout checks are for the verifier alone. A packet that carries them is never sent."""
    for file in packet.iterdir():
        if "holdout" in file.name.lower() or "HOLDOUT CHECKS" in file.read_text(errors="replace"):
            raise RuntimeError(f"refusing to send {file}: it carries holdout text")
