"""Use cases around the lab's evidence: record a step, audit the ledger, collect a session, read its status.

Honesty rule of the lab: every claim gets a number from a run that is in the log. These are the commands that
put it there and check that it is still there.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

from ..domain import evidence as rules
from ..ports import EvidenceStore, PodHost


def record_step(store: EvidenceStore, step: str, title: str, commands: Sequence[str] = (),
                inputs: Sequence[str] = (), outputs: Sequence[str] = (), result: str = "", note: str = "",
                removed: Sequence[str] = ()) -> dict:
    """Append one entry to the ledger: what is needed to check or repeat the step. `removed` names files or
    folders this step retired on purpose, from the repo root: the audit then accepts their absence, given the
    recorded versions are in git."""
    when = store.now()
    entry = {"step": step, "title": title, "root": "repo", "utc": when["utc"], "et": when["et"],
             "commands": list(commands),
             "inputs": [store.describe(path) for path in inputs],
             "outputs": [store.describe(path) for path in outputs],
             "result": result, "note": note, "commits": store.commits(), "tools": store.tools()}
    if removed:
        entry["removed"] = [str(path).rstrip("/") for path in removed]
    store.append(entry)
    return entry


def audit_ledger(store: EvidenceStore) -> rules.Audit:
    """The audit rule (domain/evidence.py) applied to the real ledger and the real disk."""
    return rules.audit(store.entries(), store.moved(), store.root(), files=store,
                       record_folders=store.record_folders(), sessions=store.sessions())


@dataclass(frozen=True)
class Collected:
    record: str
    pod_bundle: bool                # False when the pod no longer answered: its half is skipped, and said so
    kept: list[str]                 # what is now in the record folder for this round
    holdout_text_in: list[str]      # files in the readable copy that carry holdout text: a warning, never silent


def collect_session(store: EvidenceStore, record: str, ticket_id: str, run_folder: str,
                    pod: Optional[PodHost]) -> Collected:
    """Everything a round produced, into runs/records/<record>/, before the pod is stopped: the pod's metrics
    and logs, the whole run folder as one archive, and its small files unpacked for reading."""
    bundle = store.keep_pod_bundle(record, pod) if pod is not None else False
    kept = store.keep_run(record, ticket_id, run_folder)
    with_holdout_text = store.holdout_text_in(record, ticket_id, run_folder)
    return Collected(record, bundle, kept, with_holdout_text)


def session_status(store: EvidenceStore, record: str, ticket_id: str, run_name: str, timeline: list[dict],
                   pod: Optional[PodHost]) -> dict:
    """One read of a running round: both wall clocks, where the round is, and each session's figures from the
    pod (None when there is no pod to ask)."""
    finished = [event["stage"] for event in timeline if event.get("phase") == "end"]
    clocks = rules.clocks(store.clock(record), ticket_id, store.now()["epoch"])
    return {"record": record, "ticket": ticket_id, **clocks,
            "last_stage_finished": finished[-1] if finished else None,
            "stages_finished": finished,
            "sessions": store.pod_sessions(pod, run_name) if pod is not None else None}
