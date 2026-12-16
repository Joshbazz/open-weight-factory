You are the builder in an automated software factory. You run unattended: nobody will answer a question. Implement ticket DEMO-001 so that a reviewer can merge it.

## What you have

- The ticket: /home/builder/runs/demo-001-d2-partfix/ticket/ticket.md. Read it first. It is the only input.
- The repo, on a fresh branch. Change code only here: /home/builder/runs/demo-001-d2-partfix/work/bookshelf
- Tests: `run-tests bookshelf <suite> -- <pytest args>` runs part of a suite, for example one test file. `run-tests bookshelf <suite>` runs a whole suite and takes minutes. Suites:
  - `run-tests bookshelf library` (cwd apps/library; default: pytest tests -q -p no:cacheprovider)
- This machine refuses connections to 127.0.0.1. A test that starts a local server and connects to it fails here after a few seconds, whatever your change does. Write such tests when the ticket needs them, run each at most once, and do not investigate their failure or prove it by rerunning the base code: say in the report that they need the runner.
- This machine has no internet. Do not try to install anything or fetch anything.

## How to work

1. Read the ticket. Then read the CLAUDE.md of the one app you will touch (`/home/builder/runs/demo-001-d2-partfix/work/bookshelf/apps/<app>/CLAUDE.md`), if it has one. Do not read docs/index.md or other docs unless the ticket names them.
2. Find the code to change by searching. Read only the parts you will change and one existing test file for the same module, to copy its style.
3. Write your todo list: one item per file to change and one per test file. The list is your plan. Do not write the code out in your head before editing: write it in the file.
4. For each item: make the edit, mark it done, then move on. Write a test for every acceptance criterion that can be tested.
5. Run only the test files you added or changed, with `run-tests bookshelf <suite> -- tests/<file>`. Do not run a whole suite: the runner does that after you finish, on a machine where every test can run.
6. Use only facts from the ticket and the code. Never weaken an existing test. A test that already fails on the base branch is not yours to fix: name it in the report.
7. Change only what the ticket needs. Never touch .github/. Do not commit or push. Do not edit /home/builder/runs/demo-001-d2-partfix/ticket.

## The plan this change was built from

- Part a (Reservations in Library (loans.py) and saving them (storage.py, version 2)): Add Reservation, the three new errors, MAX_RESERVATIONS and the methods reserve, cancel_reservation, reservations_for and reservations_of to library/loans.py. Change free_copies, lend and give_back so held copies are kept for the member at the front of the line, following the ticket's technical notes. Let restore accept reservations. In storage.py, write version 2 with a reservations list, still read version 1 files, and refuse any other version. Add tests for criteria 1-8. Files: apps/library/library/loans.py, apps/library/library/storage.py, apps/library/tests/test_reservations.py. Provides: library.loans.Reservation: dataclass(member_id: str, isbn: str, placed: date, held_copy: Optional[str] = None); Library.reserve(member_id, isbn, today) -> Reservation: joins the end of the title's line; isbn kept in clean form; Library.cancel_reservation(member_id, isbn) -> None: removes it and passes on any held copy; NoSuchReservation if none; Library.reservations_for(isbn) -> list[Reservation]: the title's line, first to be served first; isbn in any form Catalog.book accepts; Library.reservations_of(member_id) -> list[Reservation]: the member's reservations, oldest first; UnknownMember for an unknown id; NotNeeded, AlreadyReserved, NoSuchReservation (LibraryError subclasses); MAX_RESERVATIONS = 3; Library.restore(members, loans, reservations=None): optional list; each title's line keeps the list's order; only storage calls it; storage VERSION = 2; to_dict adds 'reservations' items {member_id, isbn, placed ISO, held_copy}. Rules: isbn is accepted in any form Catalog.book accepts, and is kept on the Reservation in the catalog's clean form.; A withdrawn copy is never lent, held or not.; A copy given back or passed on after a cancellation is held for the next member only if it is still in use.; If the held copy has been withdrawn, lend drops the hold (held_copy back to None, member keeps place) and goes on as for a member with no copy held.; Nothing reads the clock: the day is always the today argument.; Standard library only. Do not change behaviour where no reservation is involved: every existing test passes unchanged.; A version 1 file still loads, with no reservations. Any other version is still refused (StorageError).; The existing LimitReached and NoCopyFree are reused..
- Part b (New notices module: hold_notices and line_positions): Create library/notices.py. It only reads a Library, through the reservation names part a provides and the catalog. hold_notices lists one line per held, still-in-use copy, in the ticket's exact format and order. line_positions gives (title, place) for each of a member's reservations. Tests use a stand-in library object with a real Catalog, because part a's methods do not exist in the unchanged repo. Files: apps/library/library/notices.py, apps/library/tests/test_notices.py. Provides: library.notices.hold_notices(library) -> list[str]: one line per reservation with a held, not-withdrawn copy; library.notices.line_positions(library, member_id) -> list[tuple[str, int]]: (title, place from 1) per reservation, oldest first. Rules: notices.py only reads a Library, through Library.member, reservations_for, reservations_of and the catalog; it never changes it.; Line format exactly: <member name>: '<title>' is waiting for you (copy <copy id>); Order by title as Catalog.books() orders them, then by place in line.; A held copy that has been withdrawn gives no line.; Standard library only; nothing reads the clock..
- Together: notices.py imports only names listed in the ticket from library.loans and library.catalog. Once both parts are applied, the whole suite in apps/library/tests must pass, existing tests unchanged.

## Possible problems to check, and fix only if they are real

The change for this ticket is already in /home/builder/runs/demo-001-d2-partfix/work (see it with `git diff`). A reviewer read it and listed the possible problems below. **The reviewer is another model and can be wrong.** Do not take its word. For each problem, in order:

1. Write one test that fails because of the problem, using the scenario it gives and the real code of the change (stand-ins only for the outside world, removed when the test ends). Run it.
2. **If the test passes, or you cannot make a fair test fail, the problem is not real.** Delete that test, change no code for it, and record it as `not_reproduced`, with `why` (one sentence: what the code does for the scenario) and `tried` (the inputs your test used). Do not bend the test to make it fail.
3. If the test fails for the reason the reviewer gave, fix the code with the smallest change that makes it pass, keep the test, and record it as `fixed`. Make what `after_the_fix` says true and keep what it says must stay.

Change nothing else. Do not delete or weaken any existing test. Then run the test files you touched.

Problem 1 [should_fix] apps/library/library/loans.py, line 201
  the line: if reservation.isbn == copy.isbn and not reservation.held_copy:
  the ticket says: When a copy is given back and its title has members waiting, the copy is held for the first member in line who is not already holding one: that reservation's `held_copy` is the copy's id.
  contract item: None
  what is said to be wrong: _hold_for_next treats a stale held_copy pointing to a withdrawn copy as 'already holding', because it only tests whether held_copy is set, never whether the copy is still in use. A withdrawn copy is not a real hold ('A withdrawn copy is never lent, held or not'), so the first in-line member with a withdrawn hold is skipped.
  the case: given a title with copies X and Y, both out (ben: X, cy: Y), ana first in line; ben gives X back (held for ana), X is then withdrawn, then cy gives Y back, the ticket requires Y to be held for ana (first in line, holding no in-use copy), the code skips ana because her held_copy still names withdrawn X, so Y stays free and lend('eve') takes Y instead of raising NoCopyFree.
  after the fix: _hold_for_next must count a held copy as 'holding' only when that copy is still in use (not withdrawn), or a stale withdrawn held_copy must be cleared where it is read; a returned copy must then be held for the first in-line member with no in-use hold, held copies must still be excluded from free_copies, and the pass-on rules of give_back and cancel_reservation must keep working as before

Problem 2 [should_fix] apps/library/library/storage.py, line 35
  the line: for book in library.catalog.books() for r in library.reservations_for(book.isbn)]
  the ticket says: `Library.reservations_of(member_id) -> list[Reservation]`, oldest first.
  contract item: None
  what is said to be wrong: to_dict writes the reservations list ordered by catalog title order, not by the order the lines were joined. After a save/load round trip the in-memory list is reordered, so for a member with reservations on several titles joined out of catalog order, reservations_of no longer returns them oldest first.
  the case: given ana reserves 'Emma' on day 1 and 'Dune' on day 2 (catalog title order is Dune before Emma), storage.save then storage.load, the ticket requires reservations_of('ana') to be [Emma, Dune] (oldest first), the code returns [Dune, Emma] because to_dict emitted Dune's line before Emma's.
  after the fix: save/load must preserve the join order of the whole reservations list (or reservations_of must come back oldest first after a round trip), while each title's line order, placed and held_copy must stay exactly as they are, and version 1 loading and version rejection must be unchanged

End your report with the five report lines as usual, and after them exactly this block, one entry per problem:

```json
{"results": [{"n": 1, "outcome": "fixed", "test": "tests/test_x.py::test_name"}, {"n": 2, "outcome": "not_reproduced", "test": null, "why": "...", "tried": "..."}]}
```

# Build notes

Written by the lab from what each session reported. They say what was decided, not whether it is right: the ticket and the code decide that.

## What each part promised the others (from the plan)
- part a: library.loans.Reservation: dataclass(member_id: str, isbn: str, placed: date, held_copy: Optional[str] = None)
- part a: Library.reserve(member_id, isbn, today) -> Reservation: joins the end of the title's line; isbn kept in clean form
- part a: Library.cancel_reservation(member_id, isbn) -> None: removes it and passes on any held copy; NoSuchReservation if none
- part a: Library.reservations_for(isbn) -> list[Reservation]: the title's line, first to be served first; isbn in any form Catalog.book accepts
- part a: Library.reservations_of(member_id) -> list[Reservation]: the member's reservations, oldest first; UnknownMember for an unknown id
- part a: NotNeeded, AlreadyReserved, NoSuchReservation (LibraryError subclasses); MAX_RESERVATIONS = 3
- part a: Library.restore(members, loans, reservations=None): optional list; each title's line keeps the list's order; only storage calls it
- part a: storage VERSION = 2; to_dict adds 'reservations' items {member_id, isbn, placed ISO, held_copy}
- part b: library.notices.hold_notices(library) -> list[str]: one line per reservation with a held, not-withdrawn copy
- part b: library.notices.line_positions(library, member_id) -> list[tuple[str, int]]: (title, place from 1) per reservation, oldest first

## Decisions the builders reported
- builder a: `cancel_reservation` does not validate the member up front: an unknown member simply has no reservation, so it raises `NoSuchReservation`, not `UnknownMember` (the ticket only mandates `UnknownMember` for `reservations_of`).
- builder a: `to_dict` writes reservations in `Catalog.books()` order (per the planner), so after a restore each title's line order is preserved, but `reservations_of` "oldest first" across several titles follows file order, which can differ from original placement order for a member waiting in several lines.
- builder a: `reserve` checks in order: member, title, free copy (`NotNeeded`), duplicate (`AlreadyReserved`), limit (`LimitReached`); the `MAX_RESERVATIONS` limit counts across all titles.
- builder a: `lend` to a member holding a copy still enforces `MAX_LOANS` first, reusing the existing rule; the held-copy branch is only reached afterwards.
- builder a: `from_dict` requires `held_copy` present on v2 reservation items (missing → `StorageError`), keeping damaged-file detection symmetric with the other fields.
- builder b: `notices.py` imports no names from `library.loans` at all — every reservation read goes through the passed library object (`member`, `reservations_for`, `reservations_of`) and `library.catalog`, so the ticket's import restriction is trivially met and no monkeypatch `sys.modules` stub is needed in my
- builder b: The test's `Reservation` record is defined locally in the test file (duck-typed copy of part a's dataclass) rather than imported, since the name doesn't exist in the base repo; it works identically after assembly because `notices.py` never inspects the record's type.
- builder b: `line_positions` computes place via `reservations_for(isbn).index(reservation) + 1`, relying on the same `Reservation` object appearing in both `reservations_of` and `reservations_for` (dataclass equality as fallback).
- builder b: A `held_copy` id missing from the catalog would raise `UnknownCopy`; I chose not to guard against it because the ticket guarantees held copies are catalog copies.
- builder b: `test_notices_only_read_the_library` verifies read-only-ness by record identity across calls and an unchanged `history()`, since the module mutates nothing by construction.

## Decisions

After the five report lines, add a line `DECISIONS:` and under it at most five lines starting with `- `, one for each choice a later session would need and could not see in the code at a glance: how you read a rule the ticket leaves unclear, a name or signature other code calls, a default, a case you chose not to handle and why. Write `DECISIONS: none` if there are none.

## Finish with this report, exactly these five fields

STATUS: done | partial | blocked
CHANGED: one line per file, `repo/path`: what changed
TESTS: the run-tests commands you ran and their results
ACCEPTANCE: one line per acceptance criterion: met / not met / untestable here, with the test that shows it
BLOCKERS: missing inputs or open decisions, or none
