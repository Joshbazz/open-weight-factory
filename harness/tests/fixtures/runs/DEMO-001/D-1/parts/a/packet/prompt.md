You are the builder in an automated software factory. You run unattended: nobody will answer a question. Implement ticket DEMO-001 so that a reviewer can merge it.

## What you have

- The ticket: /home/builder/runs/demo-001-d1-a/ticket/ticket.md. Read it first. It is the only input.
- The repo, on a fresh branch. Change code only here: /home/builder/runs/demo-001-d1-a/work/bookshelf
- Tests: `run-tests bookshelf <suite> -- <pytest args>` runs part of a suite, for example one test file. `run-tests bookshelf <suite>` runs a whole suite and takes minutes. Suites:
  - `run-tests bookshelf library` (cwd apps/library; default: pytest tests -q -p no:cacheprovider)
- This machine refuses connections to 127.0.0.1. A test that starts a local server and connects to it fails here after a few seconds, whatever your change does. Write such tests when the ticket needs them, run each at most once, and do not investigate their failure or prove it by rerunning the base code: say in the report that they need the runner.
- This machine has no internet. Do not try to install anything or fetch anything.

## How to work

1. Read the ticket. Then read the CLAUDE.md of the one app you will touch (`/home/builder/runs/demo-001-d1-a/work/bookshelf/apps/<app>/CLAUDE.md`), if it has one. Do not read docs/index.md or other docs unless the ticket names them.
2. Find the code to change by searching. Read only the parts you will change and one existing test file for the same module, to copy its style.
3. Write your todo list: one item per file to change and one per test file. The list is your plan. Do not write the code out in your head before editing: write it in the file.
4. For each item: make the edit, mark it done, then move on. Write a test for every acceptance criterion that can be tested.
5. Run only the test files you added or changed, with `run-tests bookshelf <suite> -- tests/<file>`. Do not run a whole suite: the runner does that after you finish, on a machine where every test can run.
6. Use only facts from the ticket and the code. Never weaken an existing test. A test that already fails on the base branch is not yours to fix: name it in the report.
7. Change only what the ticket needs. Never touch .github/. Do not commit or push. Do not edit /home/builder/runs/demo-001-d1-a/ticket.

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

A planner divided this ticket into 3 parts. **You build part a only: Reservations in library/loans.py.** The other parts are being
built right now by other builders, each from the same unchanged repo as yours. You cannot see their work and
they cannot see yours. All parts are put together afterwards. The planner wrote a contract, not a design: read
the ticket and the code, and design and write your part yourself.

Scope: Add the Reservation dataclass, MAX_RESERVATIONS, the errors NotNeeded, AlreadyReserved and NoSuchReservation, and the Library methods reserve, cancel_reservation, reservations_for and reservations_of. Holding: a copy that is given back is held for the first waiting member who has no hold yet. A held copy leaves free_copies. lend serves the holder and drops holds on withdrawn copies. restore takes an optional list of reservations. Tests go in a new test file.

Files you own (create or change only these; if your part truly cannot be finished without another file, change
it and name it under BLOCKERS):
  - apps/library/library/loans.py
  - apps/library/tests/test_reservations.py

Worth reading first:
  - apps/library/library/loans.py
  - apps/library/library/catalog.py
  - apps/library/tests/test_loans.py

What your part must provide (the other parts rely on these names and this behaviour exactly):
  - library.loans.Reservation: dataclass(member_id: str, isbn: str, placed: date, held_copy: Optional[str] = None); isbn in clean catalog form
  - library.loans.MAX_RESERVATIONS = 3; errors NotNeeded, AlreadyReserved, NoSuchReservation, each a LibraryError subclass
  - Library.reserve(member_id, isbn, today) -> Reservation; Library.cancel_reservation(member_id, isbn) -> None
  - Library.reservations_for(isbn) -> list[Reservation] in line order; accepts any ISBN form Catalog.book accepts
  - Library.reservations_of(member_id) -> list[Reservation] oldest first; raises UnknownMember for an unknown member
  - Library.restore(members, loans, reservations=None) -> None: reservations is a list in line order (per isbn, first served first); None or omitted means no reservations

Rules from the ticket that bind your part. Follow each one exactly and write a test for it where it can be tested:
  - New names all importable from library.loans; errors are LibraryError subclasses; reuse the existing LimitReached and NoCopyFree
  - isbn is accepted in any form Catalog.book accepts, and kept on the Reservation in the catalog's clean form
  - A withdrawn copy is never lent, held or not. A copy given back or passed on after a cancellation is held for the next member only if it is still in use
  - If the held copy was withdrawn since, lend drops the hold (held_copy back to None; member keeps their place) and goes on as for a member with no copy held
  - Nothing reads the clock: the day is always the today argument
  - Standard library only. Behaviour with no reservation involved must not change: every existing test passes unchanged
  - restore must still work when called with only members and loans (storage's existing call)

Where each change goes. The planner has read the code. Open each place, check it is right, and make the change:
do not work the location out again from scratch. If a line is wrong, say so under BLOCKERS and use your judgement.
  - `apps/library/library/loans.py`: near the top, after MAX_FINE add MAX_RESERVATIONS; after CannotRenew add the three error classes; after Loan add the Reservation dataclass
  - `apps/library/library/loans.py`: in Library.__init__ add a reservations list kept in line order; add a reservations section after the loans methods with reserve, cancel_reservation, reservations_for and reservations_of
  - `apps/library/library/loans.py`: in free_copies, also leave out copies that some reservation is holding (only when there are reservations)
  - `apps/library/library/loans.py`: in lend, before picking a free copy: if this member has a hold on a copy still in use, lend that copy and remove their reservation; if the held copy is withdrawn, clear held_copy and go on
  - `apps/library/library/loans.py`: in give_back, after closing the loan, if the copy is still in use and its title has a waiting member with no hold, set that reservation's held_copy
  - `apps/library/library/loans.py`: in restore, take an optional third argument reservations and store it in the given order
  - `apps/library/tests/test_reservations.py`: new file covering criteria 1-6, with a fixture like the one in test_loans.py

What the other parts will provide. It does not exist in your copy and will exist when the parts are put
together. Do not write it. Where your tests need it, use a stand-in:
  - (part c) library.notices.hold_notices(library) -> list[str]: one line per reservation with a held, not-withdrawn copy
  - (part c) library.notices.line_positions(library, member_id) -> list[tuple[str, int]]: (title, 1-based place) per reservation, oldest first

A stand-in must still work once the real module exists, because your tests will run again after the parts are put
together. Install it in both places Python can find it, with the monkeypatch fixture so it is removed afterwards:
`monkeypatch.setitem(sys.modules, "package.module", stub)` and `monkeypatch.setattr(package, "module", stub,
raising=False)`. In your code, import the other part's module, not names from it (`from ..pkg import module`, then
`module.func(...)`), so the stand-in and the real module are reached the same way.

The other parts (not yours; do not touch their files):
  - part b: Version 2 storage with reservations (apps/library/library/storage.py, apps/library/tests/test_storage_reservations.py)
  - part c: New library/notices.py: hold notices and line positions (apps/library/library/notices.py, apps/library/tests/test_notices.py)

Test your own files only. A test that needs another part's real code cannot pass here; say so under TESTS.

When all parts are together: Part a's Library.restore must accept an optional third argument `reservations` (list in line order) that storage passes. reservations_for and reservations_of must behave as a's `provides` lines state, because storage and notices rely on them. The whole suite runs together once all parts are merged.

Your part covers these acceptance criteria. Report ACCEPTANCE on these only:
  - 1. reserve with a free copy raises NotNeeded; with no free copy it returns the new Reservation (held_copy None), and the member is last in reservations_for(isbn)
  - 2. At most MAX_RESERVATIONS reservations, one more raises LimitReached; a duplicate raises AlreadyReserved; an unknown member raises UnknownMember, an unknown title UnknownBook
  - 3. A copy that is given back is held for the first member in line who is not already holding one (held_copy = copy id); a held copy is not in free_copies(isbn)
  - 4. lend to the holder lends that copy and removes the reservation; lend to anyone else while every copy not out is held raises NoCopyFree; a withdrawn held copy is dropped, the member keeps their place, lend goes on
  - 5. cancel_reservation removes the reservation, or raises NoSuchReservation when there is none; a copy held for them passes to the next member in line not already holding one, or becomes free
  - 6. A title with several copies can have several held at once, one per waiting member, in line order
  - 11. New tests cover the above in apps/library/tests/ (reservation behaviour part)

## Decisions

After the five report lines, add a line `DECISIONS:` and under it at most five lines starting with `- `, one for each choice a later session would need and could not see in the code at a glance: how you read a rule the ticket leaves unclear, a name or signature other code calls, a default, a case you chose not to handle and why. Write `DECISIONS: none` if there are none.

## Finish with this report, exactly these five fields

STATUS: done | partial | blocked
CHANGED: one line per file, `repo/path`: what changed
TESTS: the run-tests commands you ran and their results
ACCEPTANCE: one line per acceptance criterion: met / not met / untestable here, with the test that shows it
BLOCKERS: missing inputs or open decisions, or none
