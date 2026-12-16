"""Fakes that replay a saved run, so a stage can be run on the laptop with no pod and no Claude.

Each one answers a request with what the real thing answered in that run, and remembers what it was asked.
"""
from __future__ import annotations

import json
from dataclasses import replace
from typing import Optional, Sequence

from ...domain.records import (Change, CheckResult, CiRun, JudgeCase, OwnCheck, SessionRequest, SessionResult, SuiteRun,
                              TestList, Ticket, Verdict)
from .junit import test_list
from .run_folder import RunFolder


class ReplayBuilder:
    """The pod, replayed: a request gets the saved result of the session with the same id."""

    def __init__(self, run: RunFolder):
        self.saved = {s.id: s for s in run.sessions().values()}
        self.asked: list[SessionRequest] = []

    def run(self, requests: Sequence[SessionRequest]) -> dict[str, SessionResult]:
        self.asked += requests
        unknown = [r.id for r in requests if r.id not in self.saved]
        if unknown:
            raise KeyError(f"the saved run has no session {unknown}: "
                           f"the stage asked for something the old code did not")
        return {r.id: self.saved[r.id] for r in requests}


class ReplayChecker:
    """The gates of a saved run's first revision, replayed: the suite answers in the order it was run (each gate's
    check, then its check after a repair); CI answers from the run's own per-diff cache, so a diff the old code
    never tested is an error."""

    def __init__(self, run: RunFolder):
        gates = run.gates()
        if any("verification" in g["before"] for g in gates):
            raise NotImplementedError("this run's ticket has its own check; the replay does not cover that yet")
        self.suites = []
        for gate in gates:
            self.suites.append(suite_run(gate["before"], "after"))
            if gate.get("after"):
                self.suites.append(suite_run(gate["after"], "after-repaired"))
        # A retry's gates: gate-2.json keeps only the last, so the suite's answers come from the timeline. It does not
        # name the failing tests, so a retry whose suite (not CI) went red cannot be replayed.
        from_the_timeline = False
        for event in run.timeline():
            if event["stage"] == "suite" and event["phase"] == "end" and event["gate"].startswith("gate-2#"):
                if event["new_failures"]:
                    raise NotImplementedError("a retry left the suite itself red; the timeline does not name the tests")
                self.suites.append((SuiteRun(event["run"], (), event["crashed"], event["s"]), "after-2"))
                from_the_timeline = True
        # A round this harness made has no such timeline lines: its retry's gate record names each suite run and
        # the report it read, as the first revision's does.
        retried = run._json("gate-2.json")
        if retried and not from_the_timeline:
            self.suites.append(suite_run(retried["before"], "after-2"))
            if retried.get("after"):
                self.suites.append(suite_run(retried["after"], "after-2-repaired"))
        self.junit_dir = run.out / "junit"
        self.cache = None               # the run's own CI results; None for a run that kept none
        self.ci_asked: list[Change] = []

    def suite(self, ticket: Ticket, change: Change) -> SuiteRun:
        run, name = self.suites.pop(0)
        report = name if name.endswith(".xml") else f"{name}-{ticket.repo}-{ticket.suite}.xml"
        return replace(run, junit=str(self.junit_dir / report))

    def own_check(self, ticket: Ticket, change: Change) -> Optional[OwnCheck]:
        return None

    def test_list(self, check: CheckResult) -> TestList:
        return test_list(check.junit)

    def pod_matches_docker(self, ticket: Ticket) -> bool:
        return False

    def preflight(self, ticket: Ticket) -> None:
        return None                 # a replay runs nothing, so there is nothing to be ready for

    def ci(self, ticket: Ticket, change: Change) -> CiRun:
        self.ci_asked.append(change)
        if self.cache is None:
            raise KeyError("the saved run kept no CI result, and the stage asked for one")
        try:
            return self.cache.ci(ticket, change)
        except KeyError:
            # Runs before S32 kept one CI result, in out/ci.
            before_the_cache = self.cache.cache.parent / "ci" / "ci.json"
            if not before_the_cache.exists():
                raise
            return self.cache.read(json.loads(before_the_cache.read_text()), before_the_cache.parent)


def suite_run(saved: dict, junit_name: str) -> tuple[SuiteRun, str]:
    """gate.json lists suite and CI failures together; CI's carry a "[CI " prefix."""
    from_the_suite = tuple(x for x in saved["new_failures"] if not x.startswith("[CI "))
    run = SuiteRun(tests_run=saved["run"], crashed=saved["crashed"], seconds=saved["s"], new_failures=from_the_suite)
    return run, saved.get("junit", junit_name)


class MemoryNotes:
    """The build notes, kept in a list."""

    def __init__(self):
        self.kept: list[dict] = []

    def add(self, role: str, kind: str, **fields) -> None:
        self.kept.append({"role": role, "kind": kind, **fields})

    def entries(self) -> list[dict]:
        return list(self.kept)


class ReplayJudge:
    """The verifier, replayed: a change gets the saved verdict for its revision."""

    def __init__(self, run: RunFolder):
        self.saved = {a.change.revision: a.verdict for a in run.attempts() if a.verdict is not None}
        self.asked: list[Change] = []

    def judge(self, case: JudgeCase) -> Verdict:
        self.asked.append(case.change)
        return self.saved[case.change.revision]
