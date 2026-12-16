You are the builder in an automated software factory. You run unattended: nobody will answer a question. Implement ticket DEMO-001 so that a reviewer can merge it.

## What you have

- The ticket: /home/builder/runs/demo-001-d2-retry/ticket/ticket.md. Read it first. It is the only input.
- The repo, on a fresh branch. Change code only here: /home/builder/runs/demo-001-d2-retry/work/bookshelf
- Tests: `run-tests bookshelf <suite> -- <pytest args>` runs part of a suite, for example one test file. `run-tests bookshelf <suite>` runs a whole suite and takes minutes. Suites:
  - `run-tests bookshelf library` (cwd apps/library; default: pytest tests -q -p no:cacheprovider)
- This machine refuses connections to 127.0.0.1. A test that starts a local server and connects to it fails here after a few seconds, whatever your change does. Write such tests when the ticket needs them, run each at most once, and do not investigate their failure or prove it by rerunning the base code: say in the report that they need the runner.
- This machine has no internet. Do not try to install anything or fetch anything.

## How to work

1. Read the ticket. Then read the CLAUDE.md of the one app you will touch (`/home/builder/runs/demo-001-d2-retry/work/bookshelf/apps/<app>/CLAUDE.md`), if it has one. Do not read docs/index.md or other docs unless the ticket names them.
2. Find the code to change by searching. Read only the parts you will change and one existing test file for the same module, to copy its style.
3. Write your todo list: one item per file to change and one per test file. The list is your plan. Do not write the code out in your head before editing: write it in the file.
4. For each item: make the edit, mark it done, then move on. Write a test for every acceptance criterion that can be tested.
5. Run only the test files you added or changed, with `run-tests bookshelf <suite> -- tests/<file>`. Do not run a whole suite: the runner does that after you finish, on a machine where every test can run.
6. Use only facts from the ticket and the code. Never weaken an existing test. A test that already fails on the base branch is not yours to fix: name it in the report.
7. Change only what the ticket needs. Never touch .github/. Do not commit or push. Do not edit /home/builder/runs/demo-001-d2-retry/ticket.

## The plan this change was built from

- Part a (Reservations in Library (loans.py) and saving them (storage.py, version 2)): Add Reservation, the three new errors, MAX_RESERVATIONS and the methods reserve, cancel_reservation, reservations_for and reservations_of to library/loans.py. Change free_copies, lend and give_back so held copies are kept for the member at the front of the line, following the ticket's technical notes. Let restore accept reservations. In storage.py, write version 2 with a reservations list, still read version 1 files, and refuse any other version. Add tests for criteria 1-8. Files: apps/library/library/loans.py, apps/library/library/storage.py, apps/library/tests/test_reservations.py. Provides: library.loans.Reservation: dataclass(member_id: str, isbn: str, placed: date, held_copy: Optional[str] = None); Library.reserve(member_id, isbn, today) -> Reservation: joins the end of the title's line; isbn kept in clean form; Library.cancel_reservation(member_id, isbn) -> None: removes it and passes on any held copy; NoSuchReservation if none; Library.reservations_for(isbn) -> list[Reservation]: the title's line, first to be served first; isbn in any form Catalog.book accepts; Library.reservations_of(member_id) -> list[Reservation]: the member's reservations, oldest first; UnknownMember for an unknown id; NotNeeded, AlreadyReserved, NoSuchReservation (LibraryError subclasses); MAX_RESERVATIONS = 3; Library.restore(members, loans, reservations=None): optional list; each title's line keeps the list's order; only storage calls it; storage VERSION = 2; to_dict adds 'reservations' items {member_id, isbn, placed ISO, held_copy}. Rules: isbn is accepted in any form Catalog.book accepts, and is kept on the Reservation in the catalog's clean form.; A withdrawn copy is never lent, held or not.; A copy given back or passed on after a cancellation is held for the next member only if it is still in use.; If the held copy has been withdrawn, lend drops the hold (held_copy back to None, member keeps place) and goes on as for a member with no copy held.; Nothing reads the clock: the day is always the today argument.; Standard library only. Do not change behaviour where no reservation is involved: every existing test passes unchanged.; A version 1 file still loads, with no reservations. Any other version is still refused (StorageError).; The existing LimitReached and NoCopyFree are reused..
- Part b (New notices module: hold_notices and line_positions): Create library/notices.py. It only reads a Library, through the reservation names part a provides and the catalog. hold_notices lists one line per held, still-in-use copy, in the ticket's exact format and order. line_positions gives (title, place) for each of a member's reservations. Tests use a stand-in library object with a real Catalog, because part a's methods do not exist in the unchanged repo. Files: apps/library/library/notices.py, apps/library/tests/test_notices.py. Provides: library.notices.hold_notices(library) -> list[str]: one line per reservation with a held, not-withdrawn copy; library.notices.line_positions(library, member_id) -> list[tuple[str, int]]: (title, place from 1) per reservation, oldest first. Rules: notices.py only reads a Library, through Library.member, reservations_for, reservations_of and the catalog; it never changes it.; Line format exactly: <member name>: '<title>' is waiting for you (copy <copy id>); Order by title as Catalog.books() orders them, then by place in line.; A held copy that has been withdrawn gives no line.; Standard library only; nothing reads the clock..
- Together: notices.py imports only names listed in the ticket from library.loans and library.catalog. Once both parts are applied, the whole suite in apps/library/tests must pass, existing tests unchanged.

## This is a second attempt

Your first attempt is already in /home/builder/runs/demo-001-d2-retry/work. A check of it found the problems below. Fix them, keep what was right, and report on the whole change.

Verifier summary: The library code meets every acceptance criterion when read: reserve, give_back, lend, cancel_reservation, storage v1/v2 and notices all do what the ticket asks, and the suite passes (69/69 in the junit report; gates.json has nothing in hard or fix and no test edits). Bash was denied in this session, so I could not run run-tests myself. The evidence is the code, the new tests and the junit report. One should_fix is left: tests/test_notices.py tests notices.py only against a hand-made stand-in Library and a duplicate Reservation class, never against the real Library. Its docstrings also say the real methods are 'not present yet', which is false. Criterion 11 wants new tests that cover the feature, so the notices tests must use the real Library.
- [should_fix] apps/library/tests/test_notices.py:18-67 (Reservation stand-in, StandInLibrary, library fixture): The notices tests never use the real library.loans.Library or library.loans.Reservation. They define their own duplicate Reservation dataclass and a StandInLibrary subclass that overrides reservations_for and reservations_of with its own list, and holds are set by poking held_copy through a test-only hold() method. The docstrings say the real reservation methods are 'not present yet', which is false in this change. As a result, nothing checks that hold_notices and line_positions work with the real reserve / give_back / cancel_reservation / Catalog.withdraw_copy flow, and a change to the real Library's line order would not be caught. After the fix: test_notices.py imports Library (and Reservation if it needs it) from library.loans, has no stand-in classes or 'part a' wording, and builds its state only through the real API (catalog.add_book/add_copy, join, lend, reserve, give_back, cancel_reservation, catalog.withdraw_copy). It keeps the same assertions: exact line format with the member's name, order by Catalog.books() title and then place in line, no line for an unheld or withdrawn hold, line_positions oldest first counting from 1, [] for a member waiting for nothing, UnknownMember for an unknown member, and notices leaving the library unchanged. Add one line_positions case where a member ahead cancels and the place moves up. No production code changes are needed.
- [note] apps/library/library/loans.py:75-87 (lend, no-hold path): A member who is in line without a held copy and borrows a free copy of that title (for example after their withdrawn hold was dropped) keeps their reservation, so the next copy given back is held for someone who already has the title. The ticket's wording ('keeps their place … goes on as if no copy were held') allows this, and test_a_withdrawn_hold_is_dropped_and_lend_goes_on_as_if_nothing_were_held asserts it. It is noted for the reader and does not need a change. After the fix: no change is required here; keep the current behaviour unless the ticket owner decides otherwise.
- [note] apps/library/library/storage.py:284: `data.get('version') not in (VERSION, *LEGACY_VERSIONS)` also accepts `true` and `1.0`, because they compare equal to 1. The base check (`!= 1`) behaved the same way, so this was already there before the change. After the fix: no change is required for this ticket.

This is a small job. The change is in your working tree: see it with `git diff`. Read only the files the problems name, fix them, run the test files you touched, and report. Do not re-read the rest of the change. Do not write a long plan: note in a line or two what each problem needs, then make the first edit.

Do exactly what each problem says. Where a problem has a sentence starting "After the fix:", that sentence is the test of your change: make it true, and keep everything it says must stay. Do not replace a behaviour the problem did not ask you to change, and do not add a table, a column or a new flag unless a problem says to. When two fixes would do, take the smaller.

End with the report as five lines, each starting with the field name and a colon on the same line: `STATUS: done`, `CHANGED: ...`, `TESTS: ...`, `ACCEPTANCE: ...`, `BLOCKERS: ...`. No headings, no bold.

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
- partfix: `to_dict` needed the whole reservation list in join order, which no public `Library` name exposed; I added `Library.reservations()` (returns a copy of `_reservations`) rather than having storage reach into the private attribute, matching how storage reads everything else through public names.
- partfix: In `_hold_for_next` a stale `held_copy` pointing at a withdrawn copy is cleared in place where read, not just skipped: one rule ("a hold counts only while its copy is in use") keeps `free_copies`, `hold_notices` and a subsequent save consistent.
- partfix: `reservations_of` still returns list (join) order rather than sorting by `placed`: a caller may pass non-monotonic `today`, and "oldest first" is line-join order elsewhere in this module; the round-trip defect was fixed by making the file preserve join order, not by re-sorting.
- partfix: `lend` to a member whose held copy was withdrawn still goes through `_held_for`, which clears the stale hold and falls back to a free copy; the new `_hold_for_next` fix composes with that (covered by the two withdrawn-hold tests).

## Keep these working
The last check found these right. Your fix must not break them.
- criterion met: 1. reserve raises NotNeeded with a free copy; otherwise returns a new Reservation (held_copy None) placed last in reservations_for
- criterion met: 2. MAX_RESERVATIONS limit -> LimitReached; duplicate -> AlreadyReserved; unknown member/title -> UnknownMember/UnknownBook
- criterion met: 3. A copy given back is held for the first member in line not already holding one; held copy not in free_copies
- criterion met: 4. lend gives the held copy and removes the reservation; others get NoCopyFree; a withdrawn hold is dropped and lend goes on as normal
- criterion met: 5. cancel_reservation removes, raises NoSuchReservation, passes a held copy on or frees it
- criterion met: 6. Several copies held at once, one per waiting member, in line order
- criterion met: 7. save/load keeps reservations, order, placed, held_copy; to_dict version is 2
- criterion met: 8. Version 1 file loads with no reservations; other versions raise StorageError
- criterion met: 9. hold_notic
(cut at the view's size limit)

## Decisions

After the five report lines, add a line `DECISIONS:` and under it at most five lines starting with `- `, one for each choice a later session would need and could not see in the code at a glance: how you read a rule the ticket leaves unclear, a name or signature other code calls, a default, a case you chose not to handle and why. Write `DECISIONS: none` if there are none.

## Finish with this report, exactly these five fields

STATUS: done | partial | blocked
CHANGED: one line per file, `repo/path`: what changed
TESTS: the run-tests commands you ran and their results
ACCEPTANCE: one line per acceptance criterion: met / not met / untestable here, with the test that shows it
BLOCKERS: missing inputs or open decisions, or none
