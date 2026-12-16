"""The Planner: a session of the `claude` command, reading the ticket and the repo at the ticket's base. Which
model answers (Opus, or the open-weight model on the pod) is who_answers.py's business.

Like the judge, three steps: prepare (a folder with the ticket and a read-only view of the repo, the prompt, the
permissions), ask (the model), read (its structured answer and what it cost). It may Read, Grep and Glob; it
cannot edit and has no shell.

To add a planner that is not a `claude` session at all (another model behind this one is who_answers.py):
    1. an adapter with `plan(ticket, note, attempt) -> PlanDraft`, a `name`, and a usage that says "planner" and
       "model" beside what the call cost. The prompt (prompts/planner.p2.md) and the plan's schema
       (prompts/plan.p2.schema.json) belong to the lab, not to this adapter: a new planner is given the same two.
    2. one line in bootstrap.PLANNERS

Nothing else changes: `plan TICKET NAME --planner <name>` asks it, the same size rule refuses or keeps its plan,
the kept plan records who made it, and a harness version picks the plan by its name as it always has.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from ...domain.records import PlanDraft, Ticket
from .pod_packet import HARNESS_DIR, under_root
from .session_log import answer_of, result_lines
from .who_answers import ClaudeModel

ISOLATE = ["--setting-sources", "project,local", "--disable-slash-commands", "--strict-mcp-config"]


# The planner's prompt. A prompt a kept plan was made from is never edited: a change is a new file, so every
# saved planner run can still be rebuilt word for word (tests/replay/test_planner.py does).
#   planner.p2.md   plans kept up to 2026-11-30
#   planner.p3.md   p2, and every length limit the answer is held to (one ticket was refused five times per try for
#                   a `where` entry a few characters over a limit the prompt had not stated)
#   planner.p4.md   p3, and a rule that wiring files (registrations, units, lists, snapshots, job docs) are found
#                   and given to a part. An experiment, 2026-11-30: not the default until it is shown to help.
#   planner.p5.md   p3, and the pitfalls file (`plan --pitfalls`) to put on the parts it applies to, as
#                   constraints (12-01, from the judge's findings). Not the default until it is shown to help.
PROMPT = "planner.p3.md"

PERMISSIONS = {"allow": ["Read", "Grep", "Glob"],
               "deny": ["Edit", "Write", "Bash", "WebFetch", "WebSearch", "Agent"]}


class ClaudePlanner:
    def __init__(self, base_work: Path, out: Path, model: str = "claude-opus-5-5", harness: Path = HARNESS_DIR,
                 answers=None, prompt_file: str = PROMPT, pitfalls_file: str = ""):
        # <runs>/base/<base>/work: the repo at the ticket's base, as the checker keeps it.
        self.base_work = Path(base_work)
        self.answers = answers or ClaudeModel(model)        # who the session's model is: who_answers.py
        # The name is what `plan --planner` calls it and what a plan's "planned_by" records.
        self.name, self.model = self.answers.name, self.answers.model
        self.out, self.harness, self.prompt_file = Path(out), harness, prompt_file
        self.pitfalls_file = pitfalls_file      # a file in prompts/; its text fills {pitfalls} (planner.p5.md)

    def plan(self, ticket: Ticket, note: str = "", attempt: int = 1) -> PlanDraft:
        out = self.out if attempt == 1 else Path(str(self.out) + "-replan")
        prompt, settings = self.prepare(ticket, note, out)
        self.ask(prompt, settings, out)
        draft = self.read(out / "planner.jsonl")
        usd = draft.usage["usd"] if self.answers.priced else 0.0      # a pod's model is paid for as pod time
        said_by = {"planner": self.name, "model": self.model, "prompt": self.prompt_file}
        if self.pitfalls_file:
            said_by["pitfalls"] = self.pitfalls_file
        return PlanDraft(draft.plan, {**draft.usage, "usd": usd, **said_by})

    def prepare(self, ticket: Ticket, note: str, out: Path) -> tuple[str, Path]:
        """The folder the planner works in (the ticket, and a link to the repo at the base), its prompt and its
        permissions. -> (the prompt, the settings file)"""
        if not (self.base_work / ticket.repo).exists():
            raise FileNotFoundError(f"no base worktree at {self.base_work}: the checker makes it with the base suite")
        root = out.resolve() / "root"
        (root / "ticket").mkdir(parents=True, exist_ok=True)
        (root / "ticket" / "ticket.md").write_text(ticket.text)
        if not (root / "work").exists():
            os.symlink(self.base_work, root / "work")

        prompt = under_root((self.harness / "prompts" / self.prompt_file).read_text(), str(root))
        filled_in = {"ticket_key": ticket.id,
                     "retry_block": note,
                     "write_list": "\n".join(f"  - {root}/work/{r.repo}" for r in ticket.repos),
                     "max_parts_line": "Return 1 to 5 parts.",
                     "pitfalls": self.pitfalls()}
        for key, value in filled_in.items():
            prompt = prompt.replace("{%s}" % key, value)
        (out / "planner.md").write_text(prompt)

        permissions = {"defaultMode": "dontAsk",
                       "additionalDirectories": [str(root / "ticket"), str(self.base_work),
                                                 *self.linked_repos(ticket)],
                       **PERMISSIONS}
        settings = out / "planner.settings.json"
        settings.write_text(json.dumps({"permissions": permissions}, indent=1))
        return prompt, settings

    def linked_repos(self, ticket: Ticket) -> list[str]:
        """A multi-repo ticket's base folder links to each repo's checkout: where the links lead must be readable."""
        return [str((self.base_work / r.repo).resolve()) for r in ticket.repos] if ticket.multi else []

    def pitfalls(self) -> str:
        takes_one = "{pitfalls}" in (self.harness / "prompts" / self.prompt_file).read_text()
        if takes_one != bool(self.pitfalls_file):
            why = ("asks for a pitfalls file: name one with --pitfalls" if takes_one
                   else "has no place for pitfalls: use a prompt that does (planner.p5.md)")
            raise ValueError(f"{self.prompt_file} {why}")
        return (self.harness / "prompts" / self.pitfalls_file).read_text().strip() if self.pitfalls_file else ""

    def ask(self, prompt: str, settings: Path, out: Path) -> None:
        """The model call. Its whole session goes to planner.jsonl; the last line carries the plan."""
        schema = json.loads((self.harness / "prompts" / "plan.p2.schema.json").read_text())
        command = ["claude", "-p", prompt, "--model", self.model,
                   "--permission-mode", "dontAsk", "--settings", str(settings), *ISOLATE,
                   "--tools", "Read", "Grep", "Glob",
                   "--output-format", "stream-json", "--verbose", "--json-schema", json.dumps(schema),
                   *self.answers.flags]
        with self.answers.reached() as its_own, \
                open(out / "planner.jsonl", "w") as log, open(out / "planner.stderr", "w") as err:
            subprocess.run(command, cwd=out.resolve() / "root", env={**os.environ, **its_own},
                           stdin=subprocess.DEVNULL, stdout=log, stderr=err, timeout=1800)

    @staticmethod
    def read(log: Path) -> PlanDraft:
        """The plan and what it cost, from the session's last result line. No such line is an error with no plan."""
        turns = list(result_lines(log))
        if not turns:
            return PlanDraft(plan={}, usage={"usd": None, "is_error": True, "num_turns": None, "duration_s": None})
        last = turns[-1]
        usage = {"usd": last.get("total_cost_usd"),
                 "is_error": last.get("is_error"),
                 "num_turns": last.get("num_turns"),
                 "duration_s": round((last.get("duration_ms") or 0) / 1000)}
        return PlanDraft(plan=answer_of(turns), usage=usage)
