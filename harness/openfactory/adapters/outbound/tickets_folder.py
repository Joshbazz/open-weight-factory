"""Tickets from disk: tickets/manifest.json and one folder per ticket (ticket.md, plans/<name>.json,
profile.json), and tickets/_shared/critical-paths.json for the paths of each repo the lab calls critical."""
from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Optional

from ...domain.records import Plan, PlanPart, RepoAt, Ticket


class TicketsFolder:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.manifest = json.loads((self.path / "manifest.json").read_text())

    def ticket(self, ticket_id: str) -> Ticket:
        entry = self.manifest[ticket_id]
        return Ticket(id=ticket_id,
                      repo=entry["repo"],
                      base=entry["base"],
                      text=(self.path / ticket_id / "ticket.md").read_text(),
                      suite=entry.get("suite", ""),
                      app=entry.get("app", ""),
                      factory_head=entry.get("pr_head", ""),
                      also=tuple(RepoAt(other["repo"], other["base"], other.get("pr_head", ""), other.get("suite", ""))
                                 for other in entry.get("also", ())))

    def plan(self, ticket_id: str, name: str) -> Plan:
        text = (self.path / ticket_id / "plans" / f"{name}.json").read_text()
        return replace(plan_from_json(json.loads(text)), source=text)

    def save_plan(self, ticket_id: str, name: str, plan: dict) -> str:
        f = self.path / ticket_id / "plans" / f"{name}.json"
        if f.exists():
            raise FileExistsError(f"{f} is already there: a plan's name is never reused")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(plan, indent=1))
        return str(f)

    def plans(self, ticket_id: str) -> dict[str, dict]:
        folder = self.path / ticket_id / "plans"
        return {file.stem: json.loads(file.read_text()) for file in sorted(folder.glob("*.json"))}

    def holdouts(self, ticket_id: str) -> int:
        """The manifest says it one of two ways: a list of the held-out tests, or a sentence naming the holdout
        file with its count ("... (8 checks; verifier only ...)"). The count only is read, never the file."""
        said = self.manifest[ticket_id].get("holdout", [])
        if isinstance(said, str):
            counted = re.search(r"\((\d+) checks?", said)
            return int(counted.group(1)) if counted else 0
        return len(said)

    def critical(self, repo: str) -> tuple[str, ...]:
        file = self.path / "_shared" / "critical-paths.json"
        listed = json.loads(file.read_text()).get(repo, []) if file.exists() else []
        return tuple(entry["pattern"] for entry in listed)

    def factory_run(self, ticket_id: str) -> dict:
        """Two files hold the factory's own figures, written at different times in two shapes: the ticket's own
        factory-baseline.json (the factory run's measures) and _shared/factory-baseline.json (a table)."""
        entry = self.manifest[ticket_id]
        told = {"merged": bool(entry.get("pr_head")), "run": entry.get("factory_run"), "verdict": None,
                "minutes": None, "usd": None}
        own = self.path / ticket_id / "factory-baseline.json"
        shared = self.path / "_shared" / "factory-baseline.json"
        if own.exists():
            kept = json.loads(own.read_text())
            told.update(verdict=kept.get("outcome"), minutes=round((kept.get("wall_s") or 0) / 60, 1) or None,
                        usd=kept.get("run_cost_total_usd"))
        elif shared.exists() and ticket_id in json.loads(shared.read_text()):
            kept = json.loads(shared.read_text())[ticket_id]
            usd = (kept.get("builder_usd") or 0) + (kept.get("verifier_usd") or 0)
            told.update(verdict=kept.get("verdict"), minutes=kept.get("wall_min"), usd=round(usd, 2) or None)
        return told

    def save_profile(self, ticket_id: str, profile: dict) -> str:
        file = self.path / ticket_id / "profile.json"
        file.write_text(json.dumps(profile, indent=1) + "\n")
        return str(file)

    def profile(self, ticket_id: str) -> Optional[dict]:
        file = self.path / ticket_id / "profile.json"
        return json.loads(file.read_text()) if file.exists() else None

    @staticmethod
    def plan_from_run(run) -> Plan:
        """The plan a saved round was built from, with the file's own text kept."""
        text = (run.out / "plan.json").read_text()
        return replace(plan_from_json(json.loads(text)), source=text)


def plan_from_json(raw: dict) -> Plan:
    """The planner's file calls its parts "shards"; everything else in the lab calls them parts."""
    if not raw.get("shards"):
        raise ValueError("the plan has no parts")
    return Plan(integration=raw.get("integration") or "", parts=tuple(
        PlanPart(id=p["id"], title=p.get("title", ""), scope=p.get("scope", ""),
                 write_files=tuple(p.get("write_files", ())), read_files=tuple(p.get("read_files", ())),
                 provides=tuple(p.get("provides", ())), constraints=tuple(p.get("constraints", ())),
                 where=tuple(p.get("where", ())), acceptance=tuple(p.get("acceptance", ())))
        for p in raw["shards"]))
