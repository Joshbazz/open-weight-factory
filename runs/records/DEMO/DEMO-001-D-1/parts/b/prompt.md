You are the builder in an automated software factory. You run unattended: nobody will answer a question. Implement ticket DEMO-001 so that a reviewer can merge it.

## What you have

- The ticket: /home/builder/runs/demo-001-d1-b/ticket/ticket.md. Read it first. It is the only input.
- The repo, on a fresh branch. Change code only here: /home/builder/runs/demo-001-d1-b/work/bookshelf
- Tests: `run-tests bookshelf <suite> -- <pytest args>` runs part of a suite, for example one test file. `run-tests bookshelf <suite>` runs a whole suite and takes minutes. Suites:
  - `run-tests bookshelf library` (cwd apps/library; default: pytest tests -q -p no:cacheprovider)
- This machine refuses connections to 127.0.0.1. A test that starts a local server and connects to it fails here after a few seconds, whatever your change does. Write such tests when the ticket needs them, run each at most once, and do not investigate their failure or prove it by rerunning the base code: say in the report that they need the runner.
- This machine has no internet. Do not try to install anything or fetch anything.

## How to work

1. Read the ticket. Then read the CLAUDE.md of the one app you will touch (`/home/builder/runs/demo-001-d1-b/work/bookshelf/apps/<app>/CLAUDE.md`), if it has one. Do not read docs/index.md or other docs unless the ticket names them.
2. Find the code to change by searching. Read only the parts you will change and one existing test file for the same module, to copy its style.
3. Write your todo list: one item per file to change and one per test file. The list is your plan. Do not write the code out in your head before editing: write it in the file.
4. For each item: make the edit, mark it done, then move on. Write a test for every acceptance criterion that can be tested.
5. Run only the test files you added or changed, with `run-tests bookshelf <suite> -- tests/<file>`. Do not run a whole suite: the runner does that after you finish, on a machine where every test can run.
6. Use only facts from the ticket and the code. Never weaken an existing test. A test that already fails on the base branch is not yours to fix: name it in the report.
7. Change only what the ticket needs. Never touch .github/. Do not commit or push. Do not edit /home/builder/runs/demo-001-d1-b/ticket.

## Map of the larger files you work in

Line ranges are for the code as it is before your change. To see a function, use the read tool with its line range. Do not look around with `sed`, `grep` or `python3 -c` one-liners: S26's slowest part made 87 such calls. Each `def` line below is `first-last name(arguments)`.

`apps/library/library/loans.py` (155 lines)
  14 LOAN_DAYS = ...
  15 MAX_LOANS = ...
  16 FINE_PER_DAY = ...
  17 MAX_FINE = ...
  20-21 class LibraryError
  24-25 class UnknownMember
  28-29 class NoCopyFree
  32-33 class LimitReached
  36-37 class NotOnLoan
  40-41 class CannotRenew
  45-47 class Member
  51-61 class Loan
    60-61 open(self)
  64-155 class Library
    65-68 __init__(self, catalog)
    72-77 join(self, member_id, name)
    79-83 member(self, member_id)
    85-86 members(self)
    90-93 free_copies(self, isbn)
    95-105 lend(self, member_id, isbn, today)
    107-111 give_back(self, copy_id, today)
    113-122 renew(self, copy_id, today)
    124-127 loans_of(self, member_id)
    129-132 overdue(self, today)
    134-139 fine(self, loan, today)
    141-143 history(self)
    145-148 restore(self, members, loans)
    150-155 _open_loan(self, copy_id)

## Your part of this ticket

A planner divided this ticket into 3 parts. **You build part b only: Version 2 storage with reservations.** The other parts are being
built right now by other builders, each from the same unchanged repo as yours. You cannot see their work and
they cannot see yours. All parts are put together afterwards. The planner wrote a contract, not a design: read
the ticket and the code, and design and write your part yourself.

Scope: Raise the file version to 2 and add a top-level `reservations` list with member_id, isbn, placed (ISO date) and held_copy. Write the reservations in line order, title by title. On load, accept version 1 (no reservations) or version 2, refuse any other version, and give the reservations to Library.restore. Update the module docstring. Add tests.

Files you own (create or change only these; if your part truly cannot be finished without another file, change
it and name it under BLOCKERS):
  - apps/library/library/storage.py
  - apps/library/tests/test_storage_reservations.py

Worth reading first:
  - apps/library/library/storage.py
  - apps/library/tests/test_storage.py
  - apps/library/library/loans.py

What your part must provide (the other parts rely on these names and this behaviour exactly):
  - (none)

Rules from the ticket that bind your part. Follow each one exactly and write a test for it where it can be tested:
  - The file's version becomes 2, with a new top-level list reservations whose items have member_id, isbn, placed (ISO date) and held_copy
  - A version 1 file still loads, with no reservations. Any other version is still refused (StorageError)
  - Standard library only; every existing test in test_storage.py passes unchanged
  - Damaged reservation entries are reported as StorageError, like the other damaged entries

Where each change goes. The planner has read the code. Open each place, check it is right, and make the change:
do not work the location out again from scratch. If a line is wrong, say so under BLOCKERS and use your judgement.
  - `apps/library/library/storage.py`: set VERSION to 2 and update the module docstring to show the reservations list
  - `apps/library/library/storage.py`: in to_dict, add the reservations key built from Library.reservations_for for each book in catalog.books() order, keeping line order; placed as ISO date
  - `apps/library/library/storage.py`: in from_dict, accept version 1 or 2 in the version check (keep the error message mentioning version); read reservations only for version 2, else none
  - `apps/library/library/storage.py`: in from_dict, inside the existing try block, pass the Reservation list to library.restore as its reservations argument
  - `apps/library/tests/test_storage_reservations.py`: new file; build reservations with Library.reserve/give_back as part a's contract describes, or through restore

What the other parts will provide. It does not exist in your copy and will exist when the parts are put
together. Do not write it. Where your tests need it, use a stand-in:
  - (part a) library.loans.Reservation: dataclass(member_id: str, isbn: str, placed: date, held_copy: Optional[str] = None); isbn in clean catalog form
  - (part a) library.loans.MAX_RESERVATIONS = 3; errors NotNeeded, AlreadyReserved, NoSuchReservation, each a LibraryError subclass
  - (part a) Library.reserve(member_id, isbn, today) -> Reservation; Library.cancel_reservation(member_id, isbn) -> None
  - (part a) Library.reservations_for(isbn) -> list[Reservation] in line order; accepts any ISBN form Catalog.book accepts
  - (part a) Library.reservations_of(member_id) -> list[Reservation] oldest first; raises UnknownMember for an unknown member
  - (part a) Library.restore(members, loans, reservations=None) -> None: reservations is a list in line order (per isbn, first served first); None or omitted means no reservations
  - (part c) library.notices.hold_notices(library) -> list[str]: one line per reservation with a held, not-withdrawn copy
  - (part c) library.notices.line_positions(library, member_id) -> list[tuple[str, int]]: (title, 1-based place) per reservation, oldest first

A stand-in must still work once the real module exists, because your tests will run again after the parts are put
together. Install it in both places Python can find it, with the monkeypatch fixture so it is removed afterwards:
`monkeypatch.setitem(sys.modules, "package.module", stub)` and `monkeypatch.setattr(package, "module", stub,
raising=False)`. In your code, import the other part's module, not names from it (`from ..pkg import module`, then
`module.func(...)`), so the stand-in and the real module are reached the same way.

The other parts (not yours; do not touch their files):
  - part a: Reservations in library/loans.py (apps/library/library/loans.py, apps/library/tests/test_reservations.py)
  - part c: New library/notices.py: hold notices and line positions (apps/library/library/notices.py, apps/library/tests/test_notices.py)

Test your own files only. A test that needs another part's real code cannot pass here; say so under TESTS.

When all parts are together: Part a's Library.restore must accept an optional third argument `reservations` (list in line order) that storage passes. reservations_for and reservations_of must behave as a's `provides` lines state, because storage and notices rely on them. The whole suite runs together once all parts are merged.

Your part covers these acceptance criteria. Report ACCEPTANCE on these only:
  - 7. storage.save then storage.load gives back the same reservations in the same line order, with their placed day and held_copy; storage.to_dict(library)["version"] is 2
  - 8. A version 1 file (no reservations key) loads as a library with no reservations; a file of any version other than 1 or 2 raises StorageError
  - 11. New tests cover the above in apps/library/tests/ (storage part)

## Decisions

After the five report lines, add a line `DECISIONS:` and under it at most five lines starting with `- `, one for each choice a later session would need and could not see in the code at a glance: how you read a rule the ticket leaves unclear, a name or signature other code calls, a default, a case you chose not to handle and why. Write `DECISIONS: none` if there are none.

## Finish with this report, exactly these five fields

STATUS: done | partial | blocked
CHANGED: one line per file, `repo/path`: what changed
TESTS: the run-tests commands you ran and their results
ACCEPTANCE: one line per acceptance criterion: met / not met / untestable here, with the test that shows it
BLOCKERS: missing inputs or open decisions, or none
