"""The Judge: the factory's own verifier, run through the `claude` command on this machine. Which model answers
(Opus, or the open-weight model on the pod) is who_answers.py's business and no one else's.

It works in three steps, and only the middle one needs a model:

    prepare   a blind review folder: the repo with the change applied, the ticket, the diff, the suite's report,
              and the factory's own gate record. Nothing in it names the arm, the model or the run.
    ask       the `claude` command, with the factory's verifier prompt and its verdict schema
    read      the structured answer and the session's cost, as a Verdict

The gate record and the prompt come from the factory's own code and files at the ticket's base (../../factory/<ticket>),
unmodified: the lab measures nothing in its own way. The holdout checks are read here and nowhere else.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from ...domain.records import Finding, JudgeCase, Ticket, Verdict
from ...domain.repos import split_diff
from . import factory_code
from .pod_packet import HARNESS_DIR, under_root
from .session_log import answer_of, result_lines
from .who_answers import ClaudeModel

HOLDOUT_MARK = "<!-- holdout-section -->\n"
ISOLATE = ["--setting-sources", "project,local", "--disable-slash-commands", "--strict-mcp-config"]
REPORT_FIELDS = r"^\W*(STATUS|CHANGED|TESTS|ACCEPTANCE|BLOCKERS)\b(?![^:\n]*:)\W*(.*)$"


@dataclass
class Prepared:
    """A review folder, ready for the model."""
    folder: Path
    prompt: str
    settings: Path
    notes_file: Path                # where the verifier writes its own working notes
    gates: dict                     # the factory's gate record for this change
    facts: dict
    suite_new_failures: list
    suite_total: int
    suite_ok: bool
    holdouts: int


class ClaudeJudge:
    """The Judge port through the `claude` command. Three steps, so that everything but the model call can be
    checked without the model: prepare (the review folder), ask (the model), read (its answer)."""

    def __init__(self, repo: Path, grades: Path, logs: Path, base_suite: Callable[[Ticket], dict], tickets: Path,
                 model: str = "claude-opus-5-5", harness: Path = HARNESS_DIR,
                 new_id: Callable[[], str] = lambda: secrets.token_hex(4),
                 traceparent: Callable[[], str] = lambda: "", seat: str = "", answers=None,
                 notes: tuple[str, ...] = ()):
        self.repo, self.grades, self.logs, self.tickets = Path(repo), Path(grades), Path(logs), Path(tickets)
        self.base_suite = base_suite        # the suite's result on the bare base: {"failed": [...], "run": n}
        self.answers = answers or ClaudeModel(model)        # who the session's model is: who_answers.py
        self.name, self.model = self.answers.name, self.answers.model
        self.harness, self.new_id, self.traceparent = harness, new_id, traceparent
        self.notes = tuple(notes)       # more notes from prompts/, after the one every verdict gets (LAB_JUDGE_NOTES)
        self.seat = seat                    # "" for a judge alone; "-j2" for the second of a panel: it names its logs

    def judge(self, case: JudgeCase) -> Verdict:
        suffix = self.seat + ("" if case.change.revision == 1 else f"-{case.change.revision}")
        log = self.logs / f"verifier{suffix}.jsonl"
        ready = self.prepare(case)
        try:
            started = time.time()
            self.ask(ready, case.ticket, log)
            verdict = self.read(ready, case, log, seconds=round(time.time() - started, 1))
            if ready.notes_file.exists():
                shutil.copy(ready.notes_file, self.logs / f"verification{suffix}.md")
        finally:
            for r in case.ticket.repos:
                self._git(self.checkout(case.ticket, r.repo), "worktree", "remove", "--force",
                          str(ready.folder / "work" / r.repo))
        return verdict

    # ------------------------------------------------------------------------------------------------- prepare

    def prepare(self, case: JudgeCase) -> Prepared:
        """The review folder the verifier works in: the ticket, the change as a diff and applied to a checkout,
        the gate record, the suite's report, its prompt and its permissions."""
        ticket, diff = case.ticket, case.change.diff
        gates = self.factory_module(ticket, "gates")
        folder = self.grades / self.new_id()                    # a random name: the folder says nothing about the run
        for inside in ("ticket/inputs", "review/junit", "out"):
            (folder / inside).mkdir(parents=True, exist_ok=True)
        (folder / "ticket" / "ticket.md").write_text(ticket.text)

        per_repo, new_all, total_all, suite_ok = self.repos_in(folder, case)
        facts = per_repo[ticket.repo]
        status, missing = gates.report(tidy_report(case.report))
        # Parts built apart each write their own report, so the joined one is not held to the five-field rule.
        missing_fields = [] if case.change.revision == 1 else missing
        record = gates.evaluate(status=status, missing_fields=missing_fields, per_repo=per_repo)
        (folder / "review" / "gates.json").write_text(json.dumps(record, indent=1))
        tree = folder / "work" / ticket.repo

        notes_file = tree / ".loop" / "verification.md"
        notes_file.parent.mkdir(exist_ok=True)
        prompt, holdouts = self.prompt(ticket, folder, notes_file)
        (folder / "prompt.md").write_text(prompt)       # stays in the review folder: it can hold the holdout checks
        settings = folder / "verifier.settings.json"
        settings.write_text(json.dumps(self.settings(ticket, folder, notes_file), indent=1))

        return Prepared(folder, prompt, settings, notes_file, record, facts, new_all, total_all, suite_ok=suite_ok,
                        holdouts=holdouts)

    def repos_in(self, folder: Path, case: JudgeCase) -> tuple[dict, list, int, bool]:
        """One checkout, diff, suite report and set of gate facts per repo; a one-repo ticket has one of each.
        -> (gate facts by repo, new failures, tests run, whether every compared suite is fine)"""
        ticket, gates = case.ticket, self.factory_module(case.ticket, "gates")
        diffs = split_diff(case.change.diff, [r.repo for r in ticket.repos]) if ticket.multi \
            else {ticket.repo: case.change.diff}
        reports = dict(case.check.reports) if ticket.multi else {ticket.repo: case.check.junit}
        per_repo, new_all, total_all, suite_ok = {}, [], 0, True
        for r in ticket.repos:
            view = ticket.only(r.repo) if ticket.multi else ticket
            tree = folder / "work" / r.repo
            self._git(self.checkout(ticket, r.repo), "worktree", "add", "--detach", "-q", str(tree), view.base,
                      check=True)
            if diffs[r.repo].strip():
                self._git(tree, "apply", "--binary", "-", stdin=diffs[r.repo], check=True)
            (folder / "review" / f"{r.repo}.diff").write_text(diffs[r.repo])
            compared = not ticket.multi or bool(r.suite and diffs[r.repo].strip())
            facts, new, total, ok = self.repo_facts(view, tree, diffs[r.repo], reports.get(r.repo), folder, gates,
                                                    compared, whole=ticket.multi)
            per_repo[r.repo] = facts
            new_all += [f"{r.repo}: {x}" for x in new] if ticket.multi else list(new)
            total_all += total
            suite_ok = suite_ok and ok
        return per_repo, new_all, total_all, suite_ok

    def repo_facts(self, ticket: Ticket, tree: Path, diff: str, junit: Optional[str], folder: Path, gates,
                   compared: bool, whole: bool):
        """One repo's gate facts and suite result; `ticket` is that repo's view. `compared` says whether its
        suite is held against the base: always for a one-repo ticket, as before; for a repo of a multi-repo
        ticket only when it has a suite and the change touches it (a repo of migrations has none: a gate checks it).
        -> (facts, new failures, tests run, whether its suite is fine)"""
        report = Path(junit) if junit else None
        has_report = report is not None and report.exists()
        if compared:
            failed, total = gates.junit_failures(report.read_text()) if has_report else (set(), 0)
            base = self.base_suite(ticket)
            new = gates.new_failures(base["failed"], failed)
            suite = {"base_failures": base["failed"], "after_failures": sorted(failed), "new_failures": new}
            ok = not new and total > 0 and total >= base["run"]
        else:
            new, total, suite, ok = [], 0, None, True
        facts = self.gate_facts(ticket, tree, diff, suite, whole=whole)
        if has_report:
            shutil.copy(report, folder / "review" / "junit" / f"after-{ticket.repo}-{ticket.suite}.xml")
        return facts, new, total, ok

    def gate_facts(self, ticket: Ticket, tree: Path, diff: str, suite: Optional[dict], whole: bool = False) -> dict:
        """What the factory's gate rules are given about a change: its size, its files, anything forbidden or
        secret in it, the tests it edited, and what the suite found (None: no suite held against the base).
        `whole`: one repo of a multi-repo ticket, which in the lab also gets the facts its factory keeps per kind
        of repo."""
        gates = self.factory_module(ticket, "gates")
        self._git(tree, "add", "-A", check=True)
        names = self._git(tree, "diff", "--cached", "--name-status", ticket.base, check=True).stdout
        counts = self._git(tree, "diff", "--cached", "--numstat", ticket.base, check=True).stdout
        self._git(tree, "reset", "-q", check=True)
        facts = {"changed_lines": gates.changed_lines(counts),
                 "test_lines": gates.changed_lines(counts, tests=True),
                 "files": names.strip().splitlines(),
                 "forbidden": gates.forbidden_paths(names),
                 "secrets": gates.secrets_in(diff),
                 "test_edits": gates.test_edits(names),
                 "uncovered": False,
                 "new_failures": [f"{ticket.suite}: {x}" for x in suite["new_failures"]] if suite else [],
                 "suites": {ticket.suite: suite} if suite else {}}
        return facts


    def prompt(self, ticket: Ticket, folder: Path, notes_file: Path) -> tuple[str, int]:
        """The factory's verifier prompt, its paths moved into the review folder, plus one lab note on findings.
        The section on holdout checks is kept only when the ticket has some. -> (the prompt, how many holdouts)"""
        factory_prompt = (self.factory(ticket) / "prompts" / "verifier.md").read_text()
        text, _, holdout_section = factory_prompt.partition(HOLDOUT_MARK)
        checks, how_many = self.holdout_checks(ticket)
        if checks is not None:
            text += holdout_section
        text += (self.harness / "prompts" / "verifier.note.md").read_text()
        for note in self.notes:
            text += (self.harness / "prompts" / note).read_text()
        text = under_root(text, str(folder))

        filled_in = {"ticket_key": ticket.id,
                     "write_list": "\n".join(f"  - {folder}/work/{r.repo}" for r in ticket.repos),
                     "read_list": "  - (none)",
                     "suite_list": self.suite_list(ticket),
                     "base_note": ", ".join(f"{r.repo} {r.base[:9]}" for r in ticket.repos),
                     "verification_path": str(notes_file)}
        for key, value in filled_in.items():
            text = text.replace("{%s}" % key, value)
        if checks is not None:
            text = text.replace("{holdout_checks}", checks)
        return text, how_many

    def holdout_checks(self, ticket: Ticket) -> tuple[Optional[str], int]:
        """The ticket's holdout checks, numbered H1, H2, ... as the factory's runner numbers them. Verifier only.
        -> (the text, how many), or (None, 0) for a ticket with none."""
        file = self.tickets / ticket.id / "holdouts.verifier-only.md"
        if not file.exists():
            return None, 0
        text = file.read_text()
        text = text.split("\n", 1)[1].strip() if text.startswith("HOLDOUT CHECKS") else text.strip()
        lead, checks = self.factory_module(ticket, "services").split_checks(text)
        lines = [lead, ""] if lead else []
        for number, check in enumerate(checks, 1):
            first, *rest = check.splitlines() or [""]
            lines.append("\n".join([f"H{number}. {first}"] + [f"    {line}" for line in rest]))
        return "\n".join(lines), len(checks)

    def settings(self, ticket: Ticket, folder: Path, notes_file: Path) -> dict:
        """The factory's verifier permissions: read and run tests, write nothing but its own notes."""
        settings = json.loads((self.factory(ticket) / "image" / "settings" / "verifier.json").read_text())
        settings.pop("hooks", None)

        # A rule such as "Read(//work/**)" names a container path; here it sits under the review folder.
        move = lambda rule: re.sub(r"\(//(ticket|review|work)", lambda m: f"(/{folder}/{m.group(1)}", rule)
        permissions = settings["permissions"]
        permissions["additionalDirectories"] = [f"{folder}{d}" for d in permissions.get("additionalDirectories", [])]
        allowed = [move(rule) for rule in permissions["allow"]] + ["Bash(cat*)", "Bash(grep*)"]
        permissions["allow"] = [rule for rule in allowed if ".loop/verification.md" not in rule]
        permissions["allow"] += [f"Edit(/{notes_file})", f"Write(/{notes_file})"]
        permissions["deny"] = [move(rule) for rule in permissions["deny"]]
        return settings

    def suite_list(self, ticket: Ticket) -> str:
        """Every test suite of the repo, as the factory's own runner lists them."""
        profiles = json.loads((self.factory(ticket) / "profiles.json").read_text())
        one = lambda repo, suite: (f"  - `run-tests {repo} {suite['name']}` "
                                   f"(cwd {suite['cwd']}; default: pytest {' '.join(suite['pytest'])})")
        return "\n".join(one(r.repo, suite) for r in ticket.repos
                         for suite in profiles.get(r.repo, {}).get("suites", []))

    # ----------------------------------------------------------------------------------------------------- ask

    def ask(self, ready: Prepared, ticket: Ticket, log: Path) -> None:
        """The one step that needs the model. `run-tests` on its PATH is ../bin/run-tests: the factory's own,
        in the laptop's container with no network."""
        schema = json.loads((self.factory(ticket) / "verdict.schema.json").read_text())
        env = dict(os.environ,
                   PATH=f"{self.harness / 'openfactory' / 'bin'}:{os.environ['PATH']}",
                   LAB_TICKET=ticket.id,
                   LAB_GRADE=str(ready.folder),
                   DISABLE_AUTOUPDATER="1",
                   TRACEPARENT=self.traceparent())
        command = ["claude", "-p", ready.prompt, "--model", self.model,
                   "--permission-mode", "dontAsk", "--settings", str(ready.settings), *ISOLATE,
                   "--output-format", "stream-json", "--verbose", "--json-schema", json.dumps(schema),
                   *self.answers.flags]
        with self.answers.reached() as its_own, \
                open(log, "w") as out, open(log.with_suffix(".stderr"), "w") as err:
            subprocess.run(command, cwd=ready.folder / "work", env={**env, **its_own}, stdin=subprocess.DEVNULL,
                           stdout=out, stderr=err, timeout=3600)

    # ---------------------------------------------------------------------------------------------------- read

    def read(self, ready: Prepared, case: JudgeCase, log: Path, seconds: float) -> Verdict:
        """The verdict, from the last result line of the verifier's session, with the figures kept beside it."""
        turns = list(result_lines(log))
        said = answer_of(turns)
        holdouts = said.get("holdouts") or []
        test_runs = sum(1 for line in log.read_text(errors="replace").splitlines() if '"run-tests ' in line)
        measures = {"grade_id": ready.folder.name,
                    "suite": {"run": ready.suite_total, "new_failures": ready.suite_new_failures},
                    "gates_hard": ready.gates["hard"],
                    "gates_fix": ready.gates["fix"],
                    "test_edits": ready.facts["test_edits"],
                    "files": list(case.change.files),
                    "changed_lines": ready.facts["changed_lines"],
                    "test_lines": ready.facts["test_lines"],
                    "verifier_test_calls": test_runs,
                    "verifier_turns": sum(turn.get("num_turns") or 0 for turn in turns),
                    "verifier_usage": turns[-1].get("usage") if turns else None,
                    "verifier_prompt_chars": len(ready.prompt),
                    "diff_chars": len(case.change.diff)}
        usd = round(sum(turn.get("total_cost_usd") or 0 for turn in turns), 4)
        if not self.answers.priced:
            # Not Anthropic's model: say whose verdict this is. What the command says it cost means nothing here.
            measures.update(judge=self.name, judge_model=self.model)
            usd = 0.0
        findings = tuple(Finding(found.get("severity", ""), found.get("where", ""), found.get("detail", ""))
                         for found in said.get("findings", []))
        criteria = tuple((c.get("status"), c.get("criterion", "")[:100]) for c in said.get("criteria", []))
        return Verdict(answer=said.get("verdict"),
                       suite_ok=ready.suite_ok,
                       gates_ok=ready.gates["ok"],
                       summary=said.get("summary"),
                       findings=findings,
                       criteria=criteria,
                       holdouts_total=ready.holdouts,
                       holdouts_passed=sum(h.get("result") == "pass" for h in holdouts),
                       holdouts_failed=sum(h.get("result") == "fail" for h in holdouts),
                       holdouts_by_check={str(h.get("check")): h.get("result") for h in holdouts},
                       usd=usd,
                       seconds=seconds,
                       raw=said,
                       measures=measures)

    # ------------------------------------------------------------------------------------------------- helpers

    def checkout(self, ticket: Ticket, repo: str) -> Path:
        """The repo's checkout on this machine: the judge's own for the ticket's first repo, a sibling for
        the others (../<other repo> beside ../<first repo>)."""
        return self.repo if repo == ticket.repo else self.repo.parent / repo

    def factory(self, ticket: Ticket) -> Path:
        return factory_code.snapshot(ticket, self.harness)

    def factory_module(self, ticket: Ticket, name: str):
        return factory_code.module(ticket, name, self.harness)

    @staticmethod
    def _git(where: Path, *args: str, stdin: Optional[str] = None, check: bool = False):
        return subprocess.run(["git", "-C", str(where), *args], input=stdin, text=True, capture_output=True,
                              check=check)


def tidy_report(text: str) -> str:
    """A report field written as a heading with its value on the next line becomes `FIELD: value`, so the
    factory's field check reads what the builder said (decision 28: S11's retry lost its verdict to this)."""
    lines, tidied = (text or "").splitlines(), []
    at = 0
    while at < len(lines):
        field = re.match(REPORT_FIELDS, lines[at])
        if not field:
            tidied.append(lines[at])
            at += 1
            continue
        value, after = field.group(2).strip(), at + 1
        if not value:
            # The value is on the next line that is not empty.
            while after < len(lines) and not lines[after].strip():
                after += 1
            value = lines[after].strip() if after < len(lines) else ""
            after += 1
        tidied.append(f"{field.group(1)}: {value}")
        at = after
    return "\n".join(tidied)


def saved_base_suite(runs: Path) -> Callable[[Ticket], dict]:
    """The base suite's result as the checker keeps it, per base commit and suite."""
    def read(ticket: Ticket) -> dict:
        kept = Path(runs) / "base" / ticket.base[:12] / f"base-suite-{ticket.suite}.json"
        return json.loads(kept.read_text())
    return read
