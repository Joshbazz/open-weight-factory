"""RunStore on disk: one round's folder, in the layout every run since S29 has used.

This file is the only place that knows the file names. The rest of the code speaks in records.

    <run>/out/change.diff    gate.json    score.json      revision 1
    <run>/out/change-2.diff  gate-2.json  score-2.json    revision 2 (after the first retry)
    <run>/out/ready.json                                  the outcome
    <run>/out/plan.json                                   the plan the round was built from
    <run>/parts/<id>/out/done.json, change.diff           what one pod session sent back
"""
from __future__ import annotations

import hashlib
import json
import shutil
import time
from pathlib import Path
from typing import Optional

from ...domain.records import (Assembly, Attempt, BuildResult, Change, CheckResult, CiResult, Finding, FixResult,
                              GateRecord, Outcome, Plan, RetryResult, ReviewFinding, ReviewResult, SessionResult,
                              Verdict)
from ...domain.summary import times_from
from .span_file import read_spans
from .session_log import read_session, validity
from .tickets_folder import plan_from_json


# Figures the judge's adapter reports with a verdict; score.json keeps them beside it.
SCORE_MEASURES = ("grade_id", "suite", "gates_hard", "gates_fix", "test_edits", "files", "changed_lines", "test_lines",
                  "verifier_test_calls", "verifier_turns", "verifier_usage", "verifier_prompt_chars", "diff_chars",
                  "sub_verify_catch")


def _suffix(revision: int) -> str:
    """Revision 1 has no suffix; revision 2 is "-2", and so on."""
    return "" if revision == 1 else f"-{revision}"


def diff_hash(diff: Path) -> str:
    """Ten characters that name a change by its text: "empty" for a diff with nothing in it or not there."""
    text = diff.read_bytes() if diff.exists() else b""
    return hashlib.sha256(text).hexdigest()[:10] if text.strip() else "empty"


class RunFolder:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.out = self.path / "out"

    # ---------------------------------------------------------------------------------------------------- reading

    def attempts(self) -> list[Attempt]:
        """Each revision the round got to, with its check and its verdict: change.diff, change-2.diff, ..."""
        found, revision = [], 1
        while (self.out / f"change{_suffix(revision)}.diff").exists():
            suffix = _suffix(revision)
            change = Change(revision, (self.out / f"change{suffix}.diff").read_text(errors="replace"))
            found.append(Attempt(change, self._check(suffix), self._verdict(suffix)))
            revision += 1
        return found

    def plan(self) -> Plan:
        return plan_from_json(self._json("plan.json"))

    def sessions(self) -> dict[str, SessionResult]:
        """Every pod session of the round, keyed by its folder name under parts/ ("a", "repair", "retry", ...)."""
        found = {}
        for done in sorted(self.path.glob("parts/*/out/done.json")):
            folder = done.parent.parent
            packet = folder / "packet" / "meta.json"
            session_id = json.loads(packet.read_text())["id"] if packet.exists() else folder.name
            found[folder.name] = read_session(done.parent, session_id)
        return found

    def build_assembly(self) -> Optional[dict]:
        """The assembly record as the build wrote it into meta.json."""
        return (self._json("meta.json") or {}).get("assemble")

    def ci(self) -> Optional[CiResult]:
        """CI's result on the deciding change, as the outcome recorded it; None when CI did not run."""
        raw = (self._json("ready.json") or {}).get("ci")
        if not raw:
            return None
        return CiResult(green=bool(raw.get("green")), jobs=dict(raw.get("jobs") or {}))

    def outcome(self) -> Optional[Outcome]:
        raw = self._json("ready.json")
        if raw is None:
            return None
        revision = abs(int(raw["verdict_sfx"]))                # "-1" or "-2"
        verdict = self._verdict(_suffix(revision))
        return Outcome(passed=raw["ready_for_merge"], decided_by=revision, verdict=verdict, ci=self.ci())

    # ---------------------------------------------------------------------------------------------------- writing

    def mark(self, stage: str, phase: str, **fields) -> None:
        self.out.mkdir(parents=True, exist_ok=True)
        line = {"t": round(time.time(), 2), "stage": stage, "phase": phase, **fields}
        with (self.out / "timeline.jsonl").open("a") as timeline:
            timeline.write(json.dumps(line) + "\n")

    def save_plan(self, plan: Plan) -> None:
        self._write("plan.json", plan.source)

    def save_build(self, built: BuildResult) -> None:
        self._write("change.diff", built.change.diff)
        self._write("report.md", built.report)
        every_session = list(built.sessions.values()) + list(built.first_tries.values())
        folders = [Path(session.folder) for session in every_session if session.folder]
        self._meta(sessions={session.id: session_json(session) for session in built.sessions.values()},
                   assemble=assemble_json(built.assembly),
                   validity=validity(folders))

    def save_change(self, change: Change, report: str) -> None:
        self._write("change.diff", change.diff)
        self._write("report.md", report)

    def facts(self) -> dict:
        """What `summary` reads. Which ticket and run this is comes from the folder (<ticket>/<arm>-<rep>), and
        the build's time and the time to green from the timeline: the old harness wrote all of these into meta.json,
        and a round of this one does not. Where meta.json has them, it stands."""
        arm, _, rep = self.path.name.partition("-")
        named_by_the_folder = {"ticket": self.path.parent.name, "arm": arm, "rep": rep}
        return {"meta": {**named_by_the_folder, **times_from(self.timeline()), **(self._json("meta.json") or {})},
                "measures": self._json("measures.json") or {"sessions": []},
                "score": self._json("score.json") or {},
                "score2": self._json("score-2.json")}

    def records(self) -> dict:
        """What the rounds table reads: every record the folder has, as it was written. One that is not there is
        None, or empty for a list."""
        scores, revision = [], 1
        while (self.out / f"score{_suffix(revision)}.json").exists():
            scores.append(self._json(f"score{_suffix(revision)}.json"))
            revision += 1
        diffs = [self.out / f"change{_suffix(number)}.diff" for number in range(1, revision)]
        last = diffs[-1] if diffs else self.out / "change.diff"
        return {"last_diff": last.read_text(errors="replace") if last.exists() else None,
                "meta": self._json("meta.json"),
                "change_hashes": [diff_hash(diff) for diff in diffs],
                "env": self._json("env.json"),
                "plan": self._json("plan.json"),
                "scores": scores,
                "ready": self._json("ready.json"),
                "measures": self._json("measures.json"),
                "timeline": self.timeline(),
                "spans": read_spans(self.out / "spans.jsonl")}

    def save_misfits(self, interface, fit) -> None:
        self._meta(interface_misfits=list(interface), fit_misfits=list(fit))

    def save_gate(self, gate: GateRecord, assembly: Optional[Assembly] = None) -> None:
        suffix = _suffix(gate.change.revision)
        self._write(f"change{suffix}.diff", gate.change.diff)
        self._write_json(f"gate{suffix}.json", gate_json(gate, assembly))
        if gate.change.revision == 1:
            self._meta(gate=gate_json(gate, assembly))

    def save_review(self, reviewed: ReviewResult) -> None:
        self._write_json("subverify.json", review_json(reviewed))
        self._write_json("part-review.json", {"kept": [finding_json(f) for f in reviewed.kept], "subverify": True})
        self._meta(subverify={"per_part": reviewed.per_part, "kept": len(reviewed.kept)})

    def save_fix(self, fixed: FixResult, assembly: Assembly) -> None:
        """A fix that held replaces the change and its gate record; what was there before is kept beside them."""
        if not fixed.sent:
            return self._meta(partfix={"sent": 0})
        said = list(fixed.outcomes.values())
        info = {"sent": fixed.sent,
                "session": session_json(fixed.session),
                "changed": fixed.changed,
                "outcomes": fixed.outcomes,
                "fixed": said.count("fixed"),
                "not_reproduced": said.count("not_reproduced")}
        shutil.copy(self.out / "change.diff", self.out / "change-before-partfix.diff")
        shutil.copy(self.out / "gate.json", self.out / "gate-before-partfix.json")
        if fixed.reverted:
            still_failing = list(fixed.gate.result.new_failures)[:10]
            info.update(reverted=True, reverted_because=still_failing or ["the suite did not finish"])
        elif fixed.gate:
            self._write("change.diff", fixed.change.diff)
            self._write_json("gate.json", gate_json(fixed.gate, assembly))
        self._meta(partfix=info)

    def save_verdict(self, change: Change, verdict: Verdict) -> None:
        self._write_json(f"score{_suffix(change.revision)}.json", score_json(verdict))

    def save_retry(self, tried: RetryResult) -> None:
        """The next revision's change, its gate record and meta-<n>.json. When nothing held, each attempt's work
        is kept too, so what was thrown away can still be read."""
        suffix = _suffix(tried.change.revision)
        self._write(f"change{suffix}.diff", tried.change.diff)
        if tried.carried_over:
            for number, attempt in enumerate(tried.attempts, 1):
                self._write(f"change{suffix}.attempt{number}.diff", attempt.diff)

        attempts = [{"session": session_json(attempt.session), "dir": attempt.name, "changed": attempt.changed,
                     "red": list(attempt.red), "why": attempt.why}
                    for attempt in tried.attempts]
        meta = {"session": session_json(tried.attempts[-1].session),
                "retry_number": tried.change.revision - 1,
                "findings_sent": tried.findings_sent,
                "attempts": attempts}
        if tried.gate:
            # Kept even for an attempt that was thrown away: it says why.
            self._write_json(f"gate{suffix}.json", gate_json(tried.gate))
        if tried.carried_over:
            meta["unchanged"] = True
        else:
            meta.update(gate=gate_json(tried.gate), guard=tried.guard)
        self._write_json(f"meta{suffix}.json", meta)

    def save_outcome(self, outcome: Outcome, before_ci_retry: bool = False) -> None:
        name = "ready-before-ci-retry.json" if before_ci_retry else "ready.json"
        self._write_json(name, ready_json(outcome))

    def _write(self, name: str, text: str) -> None:
        self.out.mkdir(parents=True, exist_ok=True)
        (self.out / name).write_text(text)

    def _write_json(self, name: str, value) -> None:
        self._write(name, json.dumps(value, indent=1))

    def _meta(self, **fields) -> None:
        """meta.json is the round's summary of its first revision. It is added to here and nowhere else."""
        self._write_json("meta.json", {**(self._json("meta.json") or {}), **fields})

    # ------------------------------------------------------------------------------------------- the build notes

    def add(self, role: str, kind: str, **fields) -> None:
        """Append one entry to out/ledger.jsonl. Each carries which version of the change it was written about."""
        change = self.out / "change.diff"
        written_about = hashlib.sha1(change.read_bytes()).hexdigest()[:12] if change.exists() else "-"
        entry = {"seq": len(self.entries()) + 1, "at": round(time.time(), 2), "rev": written_about,
                 "role": role, "kind": kind, **fields}
        line = json.dumps(entry)
        if "HOLDOUT CHECKS" in line or "holdout" in kind:
            raise RuntimeError("refusing to write holdout text to the build notes")
        self.out.mkdir(parents=True, exist_ok=True)
        with (self.out / "ledger.jsonl").open("a") as notes:
            notes.write(line + "\n")

    def entries(self) -> list[dict]:
        return self._lines("ledger.jsonl")

    def timeline(self) -> list[dict]:
        return self._lines("timeline.jsonl")

    def _lines(self, name: str) -> list[dict]:
        """A file of one JSON object per line, or [] when it is not there."""
        file = self.out / name
        if not file.exists():
            return []
        return [json.loads(line) for line in file.read_text().splitlines() if line.strip()]

    def gates(self) -> list[dict]:
        """The gate records of revision 1, in order. A fix moves the first aside before writing its own."""
        first = self._json("gate-before-partfix.json")
        return [first, self._json("gate.json")] if first else [self._json("gate.json")]

    # ---------------------------------------------------------------------------------------------------- helpers

    def _json(self, name: str):
        file = self.out / name
        return json.loads(file.read_text()) if file.exists() else None

    def _check(self, suffix: str) -> Optional[CheckResult]:
        """The check that stood at the end of a revision's gate: the one after the repair, when there was one."""
        raw = self._json(f"gate{suffix}.json")
        if raw is None:
            return None
        repaired = bool(raw.get("repaired"))
        last = (raw.get("after") if repaired else raw.get("before")) or {}
        return CheckResult(tests_run=last.get("run") or 0,
                           new_failures=tuple(last.get("new_failures") or ()),
                           crashed=bool(last.get("crashed")),
                           seconds=last.get("s") or 0.0,
                           repaired=repaired)

    def _verdict(self, suffix: str) -> Optional[Verdict]:
        raw = self._json(f"score{suffix}.json")
        if raw is None:
            return None
        said = raw.get("verifier_raw") or {}
        holdouts = raw.get("holdouts") or {}
        findings = tuple(Finding(found.get("severity", ""), found.get("where", ""), found.get("detail", ""))
                         for found in said.get("findings") or ())
        return Verdict(answer=raw["verdict"],
                       suite_ok=bool(raw.get("suite_ok")),
                       gates_ok=bool(raw.get("gates_ok")),
                       findings=findings,
                       summary=raw.get("summary") or "",
                       criteria=tuple(tuple(criterion) for criterion in raw.get("criteria") or ()),
                       holdouts_passed=holdouts.get("passed") or 0,
                       holdouts_failed=holdouts.get("failed") or 0,
                       holdouts_total=holdouts.get("count") or 0,
                       holdouts_by_check=holdouts.get("by_check") or {},
                       incomplete=tuple(raw.get("incomplete") or ()),
                       usd=raw.get("verifier_usd") or 0.0,
                       carried_over=raw.get("carried_over") or "",
                       seconds=raw.get("verifier_s") or 0.0,
                       raw=said,
                       measures={name: raw[name] for name in SCORE_MEASURES if name in raw})


# ---------------------------------------------------------------------------------------------------------
# Records as the files keep them. Each function gives one record the keys its file has always had, so old
# runs and new ones read alike.
# ---------------------------------------------------------------------------------------------------------


def ready_json(outcome: Outcome) -> dict:
    """An Outcome in the shape of out/ready.json, which the summary and old runs all read."""
    verdict, ci = outcome.verdict, outcome.ci
    return {"verdict_sfx": f"-{outcome.decided_by}",
            "verifier": verdict.answer if verdict else None,
            "contract": None,                                  # contract verdicts were not carried over (2026-11-26)
            "gates_ok": verdict.gates_ok if verdict else None,
            "suite_ok": verdict.suite_ok if verdict else None,
            "ci": {"green": ci.green, "jobs": ci.jobs} if ci else None,
            "ready_for_merge": outcome.passed,
            "post": outcome.label}


def assemble_json(assembly: Assembly) -> dict:
    """An Assembly in the shape meta.json keeps under "assemble"."""
    parts = {part_id: {"apply": part.applied, "files": list(part.files), "out_of_scope": list(part.out_of_scope),
                       "report_status": part.report_status}
             for part_id, part in assembly.parts.items()}
    return {"parts": parts, "same_file": list(assembly.same_file), "conflicts": assembly.conflicts}


def session_json(session: SessionResult) -> dict:
    return {"rc": session.exit_code, "timed_out": session.timed_out, "final_reason": session.reason,
            "s": session.seconds}


def gate_json(gate: GateRecord, assembly: Optional[Assembly] = None) -> dict:
    """A GateRecord in the shape of out/gate.json. The first revision's record also says what went wrong when the
    parts were joined; a retry's has no repair, and says so when it is red."""
    before = gate.before
    raw = {"before": check_json(before), "repaired": gate.repaired}
    if assembly is not None:
        raw["contract_mismatches"] = {"new_failures_at_assembly": list(before.new_failures),
                                      "same_file": list(assembly.same_file),
                                      "conflicts": assembly.conflicts}
    elif not before.green:
        raw["not_repaired"] = "left to the caller: a retry's red gate goes to a second attempt, not a repair session"
    if before.ci_failures:
        raw["before"]["ci_failures"] = list(before.ci_failures)
    if before.junit:
        # Which suite report this check read, so the round can be replayed.
        raw["before"]["junit"] = Path(before.junit).name
    if gate.misfits:
        raw["fit_misfits"] = list(gate.misfits)
    if gate.after is not None:
        after = gate.after
        raw["after"] = check_json(after)
        raw["after"]["verification_failures"] = list(after.own_check.failures) if after.own_check else []
        if after.junit:
            raw["after"]["junit"] = Path(after.junit).name
    return raw


def check_json(check: CheckResult) -> dict:
    return {"run": check.tests_run, "new_failures": list(check.new_failures), "s": check.seconds,
            "crashed": check.crashed}


def finding_json(finding: ReviewFinding) -> dict:
    """A ReviewFinding with the keys subverify.json and part-review.json use ("lens" is the part's reviewer)."""
    raw = {"severity": finding.severity, "file": finding.file, "line": finding.line, "code": finding.code,
           "ticket": finding.ticket, "problem": finding.problem, "scenario": finding.scenario,
           "after_the_fix": finding.after_the_fix, "n": finding.n, "lens": finding.part, "lens_n": finding.part_n}
    if finding.contract is not None:
        raw["contract"] = finding.contract
    if finding.also:
        raw["also"] = list(finding.also)
    return raw


def review_json(reviewed: ReviewResult) -> dict:
    """A ReviewResult in the shape of out/subverify.json."""
    return {"kept": [finding_json(finding) for finding in reviewed.kept],
            "duplicates": list(reviewed.duplicates),
            "dropped": list(reviewed.dropped),
            "per_part": reviewed.per_part}


def score_json(verdict: Verdict) -> dict:
    """A Verdict in the shape of out/score.json."""
    if verdict.answer == "incomplete":
        return {"verdict": "incomplete", "incomplete": list(verdict.incomplete), "suite_ok": False, "gates_ok": False,
                "verifier_usd": 0, "holdouts": {}}
    holdouts = {"count": verdict.holdouts_total, "passed": verdict.holdouts_passed,
                "failed": verdict.holdouts_failed, "by_check": verdict.holdouts_by_check}
    return {"verdict": verdict.answer,
            "summary": verdict.summary,
            "criteria": [list(criterion) for criterion in verdict.criteria],
            "holdouts": holdouts,
            "suite_ok": verdict.suite_ok,
            "gates_ok": verdict.gates_ok,
            "verifier_usd": verdict.usd,
            "verifier_raw": verdict.raw,
            "verifier_s": verdict.seconds,
            **verdict.measures,
            **({"carried_over": verdict.carried_over} if verdict.carried_over else {})}
