"""A library kept in one JSON file.

    {"version": 1,
     "books":   [{"isbn": ..., "title": ..., "author": ...}],
     "copies":  [{"id": ..., "isbn": ..., "withdrawn": false}],
     "members": [{"id": ..., "name": ...}],
     "loans":   [{"copy_id": ..., "member_id": ..., "out": "2026-01-05", "due": "2026-01-26",
                  "returned": null, "renewed": false}]}

Days are written as ISO dates. `save` writes the whole file beside the old one and then swaps them, so a crash
in the middle leaves the old file as it was.
"""
from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

from .catalog import Book, Catalog, Copy
from .loans import Library, Loan, Member

VERSION = 1


class StorageError(Exception):
    """The file is not a library this code can read."""


def to_dict(library: Library) -> dict:
    day = lambda value: value.isoformat() if value else None
    return {
        "version": VERSION,
        "books": [{"isbn": b.isbn, "title": b.title, "author": b.author} for b in library.catalog.books()],
        "copies": [{"id": c.id, "isbn": c.isbn, "withdrawn": c.withdrawn} for c in library.catalog.all_copies()],
        "members": [{"id": m.id, "name": m.name} for m in library.members()],
        "loans": [{"copy_id": l.copy_id, "member_id": l.member_id, "out": day(l.out), "due": day(l.due),
                   "returned": day(l.returned), "renewed": l.renewed} for l in library.history()],
    }


def from_dict(data: dict) -> Library:
    if not isinstance(data, dict) or data.get("version") != VERSION:
        found = data.get("version") if isinstance(data, dict) else None
        raise StorageError(f"this code reads version {VERSION} and the file is version {found!r}")
    day = lambda text: date.fromisoformat(text) if text else None
    try:
        catalog = Catalog()
        catalog.restore([Book(b["isbn"], b["title"], b["author"]) for b in data["books"]],
                        [Copy(c["id"], c["isbn"], bool(c.get("withdrawn", False))) for c in data["copies"]])
        library = Library(catalog)
        library.restore([Member(m["id"], m["name"]) for m in data["members"]],
                        [Loan(l["copy_id"], l["member_id"], day(l["out"]), day(l["due"]), day(l.get("returned")),
                              bool(l.get("renewed", False))) for l in data["loans"]])
    except (KeyError, TypeError, ValueError) as error:
        raise StorageError(f"the file is damaged: {error.__class__.__name__}: {error}") from None
    return library


def save(library: Library, path) -> None:
    path = Path(path)
    beside = path.with_name(path.name + ".part")
    beside.write_text(json.dumps(to_dict(library), indent=1) + "\n")
    os.replace(beside, path)


def load(path) -> Library:
    try:
        data = json.loads(Path(path).read_text())
    except json.JSONDecodeError as error:
        raise StorageError(f"the file is not JSON: {error}") from None
    return from_dict(data)


def load_or_new(path) -> Library:
    """The library in the file, or an empty one when there is no file yet."""
    return load(path) if Path(path).exists() else Library()
