"""The factory's own code and files, as they were at a ticket's base commit (../../factory/<ticket>/).

The lab measures nothing in its own way: the junit reader, the gate rules, the prompts and the test profiles are
the factory's, unmodified. Each ticket has its own snapshot, so a module is loaded under a name of its own:
two tickets in one process each get their version.

A ticket that was never built by a factory has no snapshot. It gets the kit (../../kit/), which has a snapshot's
layout: see kit/__init__.py for what is in it and what is not.
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import sys
from pathlib import Path

from ...domain.records import Ticket

HARNESS_DIR = Path(__file__).resolve().parents[3]


def snapshot(ticket: Ticket, harness: Path = HARNESS_DIR) -> Path:
    """The folder holding the factory's files for this ticket: its own snapshot, or the kit when it has none."""
    folder = Path(harness) / "factory" / ticket.id
    return folder if folder.is_dir() else Path(harness) / "kit"


def has(ticket: Ticket, name: str, harness: Path = HARNESS_DIR) -> bool:
    """Whether this ticket's snapshot has a module of that name. The kit has fewer than a factory's snapshot."""
    return (_package_folder(ticket, harness) / f"{name}.py").exists()


def profile(ticket: Ticket, harness: Path = HARNESS_DIR) -> dict:
    """The test profile of the ticket's repo, from its snapshot's profiles.json; {} for a repo not in it."""
    return json.loads((snapshot(ticket, harness) / "profiles.json").read_text()).get(ticket.repo, {})


def _package_folder(ticket: Ticket, harness: Path) -> Path:
    """The snapshot's folder of python modules: the one that holds gates.py, whatever the factory named it."""
    home = snapshot(ticket, harness)
    found = sorted(home.glob("*/gates.py"))
    if not found:
        raise FileNotFoundError(f"{home} has no folder of modules (none of its folders holds a gates.py)")
    return found[0].parent


def module(ticket: Ticket, name: str, harness: Path = HARNESS_DIR):
    """`gates`, `services`, `otel`, ... from the snapshot's package of modules. The package is loaded once per
    ticket under a name of its own ("factory_demo_001"), so its modules can import each other and two tickets'
    snapshots never mix."""
    package = f"factory_{ticket.id.replace('-', '_').lower()}"
    if package not in sys.modules:
        folder = _package_folder(ticket, harness)
        spec = importlib.util.spec_from_file_location(package, folder / "__init__.py",
                                                      submodule_search_locations=[str(folder)])
        loaded = importlib.util.module_from_spec(spec)
        sys.modules[package] = loaded
        spec.loader.exec_module(loaded)
    return importlib.import_module(f"{package}.{name}")
