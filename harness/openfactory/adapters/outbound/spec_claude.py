"""The SpecWriter and the SpecGrader as sessions of the `claude` command. Which model answers is who_answers.py's
business, as for the judge and the planner: the same writer with the pod's model behind it is `open-weight`.

    writer   reads the repo at a commit, in a worktree of its own, with Read, Grep and Glob and nothing else. It is
             told the case's brief. The repo is all it can read: no database, no boxes, no Slack. What it could
             not reach it must list, and the score shows what that cost.
    grader   reads nothing. It is given the case's answer and the draft, and marks one against the other.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from ...domain.spec_cases import SpecCase, SpecDraft, brief
from .pod_packet import HARNESS_DIR
from .session_log import answer_of, result_lines
from .who_answers import ClaudeModel

ISOLATE = ["--setting-sources", "project,local", "--disable-slash-commands", "--strict-mcp-config"]
ALL_TOOLS = ["Read", "Grep", "Glob", "Edit", "Write", "Bash", "WebFetch", "WebSearch", "Agent"]
READ_ONLY = {"allow": ["Read", "Grep", "Glob"], "deny": ["Edit", "Write", "Bash", "WebFetch", "WebSearch", "Agent"]}


def ask(prompt: str, schema: dict, where: Path, log: Path, answers, tools: tuple, settings: Path = None,
        timeout: int = 1800) -> None:
    """One session, its whole log kept."""
    command = ["claude", "-p", prompt, "--model", answers.model, "--permission-mode", "dontAsk", *ISOLATE,
               "--output-format", "stream-json", "--verbose", "--json-schema", json.dumps(schema), *answers.flags]
    if tools:
        command += ["--tools", *tools]
    if settings is not None:
        command += ["--settings", str(settings)]
    with answers.reached() as its_own, open(log, "w") as out, open(log.with_suffix(".stderr"), "w") as err:
        subprocess.run(command, cwd=where, env={**os.environ, **its_own}, stdin=subprocess.DEVNULL, stdout=out,
                       stderr=err, timeout=timeout)


def usage_of(log: Path, answers, role: str) -> dict:
    turns = list(result_lines(log))
    last = turns[-1] if turns else {}
    return {role: answers.name, "model": answers.model,
            "usd": (last.get("total_cost_usd") if answers.priced else 0.0),
            "turns": last.get("num_turns"), "seconds": round((last.get("duration_ms") or 0) / 1000),
            "is_error": last.get("is_error") if turns else True}


class ClaudeSpecWriter:
    def __init__(self, repo: Path, out: Path, answers=None, harness: Path = HARNESS_DIR):
        self.repo, self.out, self.harness = Path(repo), Path(out), harness
        self.answers = answers or ClaudeModel()
        self.name, self.model = self.answers.name, self.answers.model

    def write(self, case: SpecCase, commit: str) -> SpecDraft:
        root = self.out.resolve() / "root"
        tree = root / "repo"
        root.mkdir(parents=True, exist_ok=True)
        self._git("worktree", "add", "--detach", "-q", str(tree), commit)
        try:
            prompt = (self.harness / "prompts" / "spec-writer.md").read_text()
            prompt = prompt.replace("{root}", str(root)).replace("{brief}", brief(case))
            (self.out / "writer.md").write_text(prompt)
            settings = self.out / "writer.settings.json"
            permissions = {"defaultMode": "dontAsk", "additionalDirectories": [str(tree)], **READ_ONLY}
            settings.write_text(json.dumps({"permissions": permissions}, indent=1))
            schema = json.loads((self.harness / "prompts" / "spec.schema.json").read_text())
            ask(prompt, schema, root, self.out / "writer.jsonl", self.answers, ("Read", "Grep", "Glob"), settings)
        finally:
            self._git("worktree", "remove", "--force", str(tree))
        return self.read(self.out / "writer.jsonl")

    def read(self, log: Path) -> SpecDraft:
        said = answer_of(list(result_lines(log)))
        return SpecDraft(ticket_md=said.get("ticket_md") or "",
                         facts=tuple(said.get("facts") or ()),
                         not_read=tuple(said.get("not_read") or ()),
                         ask_a_person=tuple(said.get("ask_a_person") or ()),
                         usage=usage_of(log, self.answers, "writer"))

    def _git(self, *args: str) -> None:
        subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, text=True, check=True)


class ClaudeSpecGrader:
    def __init__(self, out: Path, answers=None, harness: Path = HARNESS_DIR):
        self.out, self.harness = Path(out), harness
        self.answers = answers or ClaudeModel()
        self.name, self.model = self.answers.name, self.answers.model

    def grade(self, case: SpecCase, draft: SpecDraft) -> dict:
        numbered = lambda items: "\n".join(f"{n}. {item}" for n, item in enumerate(items, 1)) or "(none)"
        prompt = (self.harness / "prompts" / "spec-grader.md").read_text()
        filled = {"expected": numbered(case.expected), "must_not": numbered(case.must_not),
                  "ticket": draft.ticket_md or "(no ticket)",
                  "facts": numbered(f"{fact.get('fact')} [{fact.get('evidence')}]" for fact in draft.facts),
                  "not_read": numbered(draft.not_read)}
        for key, value in filled.items():
            prompt = prompt.replace("{%s}" % key, value)
        self.out.mkdir(parents=True, exist_ok=True)
        (self.out / "grader.md").write_text(prompt)         # holds the case's answer: it stays in the run folder
        schema = json.loads((self.harness / "prompts" / "spec-grade.schema.json").read_text())
        settings = self.out / "grader.settings.json"       # it reads nothing: every tool is refused
        settings.write_text(json.dumps({"permissions": {"defaultMode": "dontAsk", "allow": [], "deny": ALL_TOOLS}}))
        ask(prompt, schema, self.out, self.out / "grader.jsonl", self.answers, (), settings)
        marks = answer_of(list(result_lines(self.out / "grader.jsonl")))
        return {"expected": marks.get("expected") or [], "must_not": marks.get("must_not") or [],
                "usage": usage_of(self.out / "grader.jsonl", self.answers, "grader")}
