"""A check on a ticket before it is sent to be built: what in its profile is known to go with trouble.

It reads the ticket's profile (domain/profile.py) and says what it sees, each with the evidence behind it. It
refuses nothing: a flag is a thing to look at before spending a round. `warn` is for what the records tie to
failure; `note` for what is only worth knowing.

The evidence, so each flag can be weighed:
    files       the Claude-only factory's own 21 judged runs of 11-16 to 11-25: verified 5 of 7 at 3 to 6 files,
                6 of 13 at 7 or more. A public benchmark finds the same shape, more steeply.
    foresight   only existing source and config files are counted: a new file can fairly have another name, and
                most files a plan "missed" were tests it named differently. Whether a plan that leaves out an
                existing source file leads to a failed round is not known: two tickets, a lead.
    the rest    reasoning from what the factory's gates and prompts need, not from counts.
"""
from __future__ import annotations

from typing import Optional

MANY_FILES = 7
MANY_CRITERIA = 10


def preflight(profile: dict, plan_name: Optional[str] = None) -> dict:
    """-> {"ready": no warn was raised, "flags": [{"level", "flag", "why"}], "expects": what it took the change to be}"""
    text, reference = profile.get("text") or {}, profile.get("reference") or {}
    past, plans = profile.get("history") or {}, profile.get("plans") or {}
    plan = plans.get(plan_name) if plan_name else None
    files = (plan or {}).get("files") or reference.get("files")
    flags = []
    say = lambda level, flag, why: flags.append({"level": level, "flag": flag, "why": why})

    if not text.get("criteria"):
        say("warn", "no acceptance criteria counted",
            "the judge marks each criterion met or not; with none under an 'Acceptance Criteria:' heading it has "
            "nothing to hold the change to")
    elif text["criteria"] > MANY_CRITERIA:
        say("note", f"{text['criteria']} acceptance criteria", "more than ten: consider two tickets")
    if not text.get("holdouts"):
        say("note", "no holdout checks", "nothing the builder cannot see is checked")
    if not text.get("files_named"):
        say("note", "the ticket names no file", "the builder and the planner have to find where the change goes")
    if files is None:
        say("note", "no plan and no reference change", "how big the change is expected to be is not known")
    elif files >= MANY_FILES:
        say("warn", f"{files} files expected",
            "seven files or more is the band where about half the factory's own runs were not verified: "
            "consider splitting the ticket")
    if plan_name and plan is None:
        say("warn", f"no plan named {plan_name}", f"this ticket's plans: {', '.join(sorted(plans)) or 'none'}")
    missed = (plan or {}).get("source_missed") or []
    if missed:
        say("warn", f"the plan gives no part {len(missed)} existing source file(s) the reference change edited",
            ", ".join(missed[:4]) + (" ..." if len(missed) > 4 else "")
            + ". A builder can still edit a file outside its part; it is recorded as out of scope.")
    if reference.get("critical"):
        say("warn", f"touches {reference['critical']} critical file(s)", ", ".join(reference["critical_files"]))
    if (reference.get("apps") or 0) > 1:
        say("note", f"touches {reference['apps']} apps", "more than one part of the repo")
    companions = past.get("usually_with_missing") or []
    if companions:
        say("note", f"{len(companions)} file(s) usually change with these and are not in the change",
            ", ".join(companions[:5]) + (" ..." if len(companions) > 5 else ""))
    return {"ready": not any(flag["level"] == "warn" for flag in flags), "flags": flags,
            "expects": {"files": files, "criteria": text.get("criteria"), "holdouts": text.get("holdouts"),
                        "plan": plan_name if plan else None}}
