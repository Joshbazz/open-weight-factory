"""Use case: work out a ticket's profile and keep it beside the ticket.

    the ticket's text  ->  how long, how many criteria, how many holdout checks (the count, never the text)
    the reference change (the factory's own merged change, when there is one)  ->  scatter, size, critical files
    those files' past, as of the base  ->  history
    the Claude-only factory's own run of the ticket  ->  that it merged, its verdict, minutes and imputed cost
    every plan kept for the ticket  ->  what it foresaw, and how well against the reference change

The profile is about the ticket, not about any run of it: it is what a round is up against. A run's own change
is profiled from its saved diff when the rounds table is made (domain/rounds.py), and set beside this.
"""
from __future__ import annotations

from ..domain.profile import change_profile, history_profile, plan_profile, text_profile
from ..domain.records import Ticket
from ..ports import History, Tickets, Workspace


def is_test_support(path: str) -> bool:
    """A file under tests that is not itself a test module."""
    name = path.rsplit("/", 1)[-1]
    in_tests = "/tests/" in f"/{path}" or name == "conftest.py"
    return in_tests and not (name.startswith("test_") and name.endswith(".py"))


def profile_ticket(ticket: Ticket, tickets: Tickets, workspace: Workspace, history: History) -> dict:
    # A ticket of several repos names its files with the repo in front, so its patterns do too.
    critical = tuple(f"{r.repo}/{pattern}" for r in ticket.repos for pattern in tickets.critical(r.repo)) \
        if ticket.multi else tickets.critical(ticket.repo)
    profile = {"ticket": ticket.id, "repo": ticket.repo, "app": ticket.app, "base": ticket.base,
               "critical_patterns": list(critical),
               "text": text_profile(ticket.text, tickets.holdouts(ticket.id)),
               "factory": tickets.factory_run(ticket.id),
               "reference": None, "history": None}
    reference_files = existing_source = None
    if ticket.factory_head:
        reference = change_profile(workspace.factory_diff(ticket), critical)
        reference_files = [file["path"] for file in reference["file_list"]]
        existed = [file["path"] for file in reference["file_list"] if file["status"] != "new"]
        # What a plan can be held to: files that were already there and are source, config, or test support
        # (a conftest.py, a snapshot, a fixture: not a test module, which a planner may fairly name anew).
        # One round in S44 failed on a conftest.py its plan gave to no part.
        existing_source = [file["path"] for file in reference["file_list"]
                           if file["status"] != "new" and (file["kind"] in ("source", "config")
                                                           or is_test_support(file["path"]))]
        profile.update(reference=reference, history=history_profile(history.history(ticket, existed)))
    profile["plans"] = {name: plan_profile(plan, reference_files, existing_source)
                        for name, plan in tickets.plans(ticket.id).items()}
    return profile
