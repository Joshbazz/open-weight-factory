## Part a



STATUS: done
CHANGED:
- `apps/library/library/loans.py`: added `MAX_RESERVATIONS = 3`, errors `NotNeeded`/`AlreadyReserved`/`NoSuchReservation`, `Reservation` dataclass; `Library` keeps `_reservations` in placement order; `free_copies` excludes held copies; `lend` lends the held copy to its member (dropping the hold first if that copy was withdrawn, keeping the member in line) else the first free copy; `give_back` holds the returned copy for the first waiting member not already holding one, unless withdrawn; new `reserve`, `cancel_reservation` (passes a held copy on, frees it when no one is waiting, `NoSuchReservation` when none), `reservations_for`, `reservations_of`; `restore` takes optional `reservations`.
- `apps/library/library/storage.py`: `VERSION = 2` (v1 files still load); `to_dict` writes a `reservations` list (`member_id`, `isbn`, `placed` ISO, `held_copy`) per title in `Catalog.books()`/line order; `from_dict` accepts versions 1 and 2, reads the (v1-missing) list and passes it to `library.restore` inside the existing try so damaged items raise `StorageError`; other versions refused.
- `apps/library/tests/test_reservations.py`: new, 21 tests for criteria 1-8 plus the ticket's binding rules (clean isbn form, withdrawn-held copy, pass-on after cancellation only while in use).
TESTS:
- `run-tests bookshelf library -- tests/test_reservations.py` → 21 passed
- `run-tests bookshelf library -- tests/test_loans.py tests/test_storage.py tests/test_catalog.py` (final combined run) → 59 passed total, all existing files unchanged
- No test in this part starts a local server; nothing needed the runner.
ACCEPTANCE:
- 1. met — `test_reserving_a_title_that_has_a_free_copy_is_not_needed`, `test_reserve_with_no_free_copy_joins_the_end_of_the_line`
- 2. met — `test_a_member_waits_in_at_most_three_lines`, `test_a_second_reservation_on_the_same_title_is_refused`, `test_reserving_checks_the_member_and_the_title`
- 3. met — `test_a_copy_given_back_is_held_for_the_first_waiting_member`
- 4. met — `test_lend_gives_the_member_the_copy_held_for_them`, `test_no_copy_free_when_every_in_use_copy_is_held`, `test_a_withdrawn_held_copy_is_not_lent`, `test_a_withdrawn_hold_is_dropped_and_lend_goes_on_as_if_nothing_were_held`
- 5. met — `test_cancelling_passes_the_held_copy_on_and_then_frees_it`, `test_cancelling_raises_when_there_is_nothing_to_cancel`, `test_cancelling_does_not_hand_out_a_withdrawn_copy`
- 6. met — `test_a_title_with_several_copies_has_several_held_in_line_order`
- 7. met — `test_reservations_come_back_from_their_file_in_line_order` (includes `to_dict(library)["version"] == 2`)
- 8. met — `test_a_version_one_file_still_loads_with_no_reservations`, `test_any_other_version_is_refused` (versions 0, 3, 99), `test_a_damaged_reservation_is_refused_with_one_kind_of_error`
BLOCKERS: none
DECISIONS:
- `cancel_reservation` does not validate the member up front: an unknown member simply has no reservation, so it raises `NoSuchReservation`, not `UnknownMember` (the ticket only mandates `UnknownMember` for `reservations_of`).
- `to_dict` writes reservations in `Catalog.books()` order (per the planner), so after a restore each title's line order is preserved, but `reservations_of` "oldest first" across several titles follows file order, which can differ from original placement order for a member waiting in several lines.
- `reserve` checks in order: member, title, free copy (`NotNeeded`), duplicate (`AlreadyReserved`), limit (`LimitReached`); the `MAX_RESERVATIONS` limit counts across all titles.
- `lend` to a member holding a copy still enforces `MAX_LOANS` first, reusing the existing rule; the held-copy branch is only reached afterwards.
- `from_dict` requires `held_copy` present on v2 reservation items (missing → `StorageError`), keeping damaged-file detection symmetric with the other fields.

## Part b



STATUS: done
CHANGED:
- `apps/library/library/notices.py`: new module. `hold_notices(library)` walks `library.catalog.books()`, then each title's `library.reservations_for(book.isbn)`, emitting exactly `<member name>: '<title>' is waiting for you (copy <copy id>)` per reservation with a held copy that is not withdrawn (`library.catalog.copy(held).withdrawn`); `line_positions(library, member_id)` calls `library.member` first (unknown id raises `UnknownMember`), then for each of `library.reservations_of(member_id)` (oldest first) returns `(title, place)` where place is `reservations_for(isbn).index(reservation) + 1`. Read-only: no mutation, no clock, stdlib only.
- `apps/library/tests/test_notices.py`: new file, 8 tests. Stand-in `StandInLibrary` subclasses the real `Library` (real `member`/`UnknownMember`/`catalog`) with a real `Catalog`, a local duck-typed `Reservation` dataclass matching part a's fields, and `reservations_for`/`reservations_of` mirroring part a's contract (line order, clean isbn).
TESTS: `run-tests bookshelf library -- tests/test_notices.py` → 8 passed in 0.02s. (Whole-suite run left to the runner, per instructions.)
ACCEPTANCE:
- 9: met — `test_a_held_copy_gets_one_line_in_the_exact_format` (exact format), `test_a_reservation_without_a_held_copy_gets_no_line` (no held copy → no line), `test_a_withdrawn_held_copy_gets_no_line_but_the_rest_of_the_line_goes_on` (withdrawn held copy → no line), `test_lines_are_ordered_by_title_as_the_catalog_orders_them_then_by_place_in_line` (catalog title order, including a line-placed-last title that must come first, then place in line).
- 10: met — `test_line_positions_count_from_one_in_each_titles_line_oldest_first` (place from 1 per title, oldest first), `test_line_positions_of_a_member_waiting_nowhere_is_empty`, `test_line_positions_of_an_unknown_member_raise` (raises `UnknownMember`).
- 11: met for my part — new tests exist in `apps/library/tests/` and pass; the whole suite can only be verified once the parts are assembled (runner runs it then). My tests are self-contained (stand-in library, real `Catalog`, only pre-existing names from `library.loans`), so they run unchanged after assembly.
BLOCKERS: none
DECISIONS:
- `notices.py` imports no names from `library.loans` at all — every reservation read goes through the passed library object (`member`, `reservations_for`, `reservations_of`) and `library.catalog`, so the ticket's import restriction is trivially met and no monkeypatch `sys.modules` stub is needed in my tests.
- The test's `Reservation` record is defined locally in the test file (duck-typed copy of part a's dataclass) rather than imported, since the name doesn't exist in the base repo; it works identically after assembly because `notices.py` never inspects the record's type.
- `line_positions` computes place via `reservations_for(isbn).index(reservation) + 1`, relying on the same `Reservation` object appearing in both `reservations_of` and `reservations_for` (dataclass equality as fallback).
- A `held_copy` id missing from the catalog would raise `UnknownCopy`; I chose not to guard against it because the ticket guarantees held copies are catalog copies.
- `test_notices_only_read_the_library` verifies read-only-ness by record identity across calls and an unchanged `history()`, since the module mutates nothing by construction.