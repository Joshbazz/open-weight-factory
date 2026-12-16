## Part a



STATUS: done
CHANGED:
- `apps/library/library/loans.py`: added `MAX_RESERVATIONS = 3`, `NotNeeded`/`AlreadyReserved`/`NoSuchReservation` (all `LibraryError` subclasses), `Reservation` dataclass (isbn kept in clean catalog form); `Library.__init__` keeps `_reservations` in line order; `free_copies` excludes held copies; `lend` serves a member's still-in-use held copy and removes the reservation, drops a withdrawn hold and goes on; `give_back` holds a still-in-use returned copy for the first in-line member with no hold; new section with `reserve`, `cancel_reservation` (passes a still-in-use held copy to the next in line), `reservations_for`, `reservations_of`; `restore` takes an optional third `reservations` argument (None/omitted → none), so storage's existing two-argument call still works.
- `apps/library/tests/test_reservations.py`: new file, 19 tests with a test_loans-style fixture (Dune with 3 copies, 5 members) covering criteria 1–6 plus withdrawn-copy, `reservations_of` ordering, and `restore` round-trips.
TESTS:
- `run-tests bookshelf library -- tests/test_reservations.py` → 19 passed (first run: 18 passed, 1 failed — my own test compared `free_copies` to id strings instead of `Copy` objects; fixed the test, rerun green).
- `run-tests bookshelf library -- tests/test_loans.py tests/test_storage.py tests/test_catalog.py` → 38 passed, confirming behaviour with no reservation is unchanged and the two-argument `restore` call from storage still works. No local-server tests; nothing in my part needs the runner.
ACCEPTANCE:
- 1. met — `test_reserving_a_book_that_still_has_a_free_copy_is_not_needed`, `test_reserving_a_book_whose_copies_are_all_out_puts_the_member_last_in_line`
- 2. met — `test_a_member_has_at_most_three_reservations`, `test_reserving_the_same_title_twice_is_no_good`, `test_reserving_requires_a_member_and_a_title` (plus `test_reserve_accepts_any_isbn_form_and_keeps_the_clean_one` for the isbn forms)
- 3. met — `test_a_copy_given_back_is_held_for_the_first_member_in_line`
- 4. met — `test_lending_to_the_member_a_copy_is_held_for_lends_them_that_copy`, `test_a_held_copy_is_not_lent_to_anyone_else`, `test_a_held_copy_that_was_withdrawn_is_dropped_and_lending_goes_on`
- 5. met — `test_cancel_reservation_removes_it`, `test_cancelling_passes_the_held_copy_to_the_next_in_line`, `test_cancelling_when_nobody_else_waits_frees_the_copy`, `test_cancelling_with_a_withdrawn_held_copy_holds_it_for_no_one`
- 6. met — `test_two_copies_can_be_held_at_once_one_per_waiter_in_line_order`
- 11. met — all in `apps/library/tests/test_reservations.py`, passing
BLOCKERS: none
DECISIONS:
- "First member in line with no hold" is read per title: the first reservation for that isbn whose `held_copy` is None; holding a copy of a *different* title does not count as "already holding one".
- In `reserve`, `AlreadyReserved` is checked before `LimitReached`, so a duplicate reservation at the cap raises the more specific error (ticket does not fix the order).
- `lend` keeps the existing `MAX_LOANS` check before serving a held copy, so a holder at the limit still gets `LimitReached` and keeps the hold (existing check order preserved).
- `free_copies` computes the held set unconditionally; the planner's "only when there are reservations" is a perf hint — behaviour is identical with no reservations and the existing tests pass unchanged.

## Part b



All done. Final report:

STATUS: done
CHANGED:
- `apps/library/library/storage.py`: `VERSION` 1→2; module docstring now shows the `reservations` list and the version-1 note; `to_dict` writes a top-level `reservations` list (title by title in `catalog.books()` order, each title's line in line order via `Library.reservations_for`, `placed` as ISO date, `held_copy` as stored); `from_dict` accepts version 1 or 2 (error message still mentions version), parses reservation entries only for version 2 inside the existing damage try-block (so damaged entries raise `StorageError`), and passes the `Reservation` list to `Library.restore` as its `reservations` keyword argument
- `apps/library/tests/test_storage_reservations.py`: new file, 13 tests; a `library.loans` stand-in (a `Reservation` dataclass plus a `Library` subclass that keeps lines and restores them) is installed with the `monkeypatch` fixture into `sys.modules` and the package attribute and removed afterwards

TESTS:
- `run-tests bookshelf library -- tests/test_storage_reservations.py` → 13 passed
- `run-tests bookshelf library -- tests/test_storage.py` → 4 failed, 5 passed here: every failure is `AttributeError: 'Library' object has no attribute 'reservations_for'` because part a's methods do not exist in this copy; rerunning `test_storage.py` against the same stand-in (throwaway plugin, not committed) gave 9 passed, so it passes unchanged once the parts are together

ACCEPTANCE:
- 7: met — `test_saving_then_loading_gives_back_the_same_reservations` (save/load round-trip, same line order, placed days and held_copy) and `test_the_file_is_version_two_and_keeps_reservations_title_by_title_in_line_order` (`to_dict(library)["version"] == 2`, exact title-by-title line order)
- 8: met — `test_a_version_one_file_loads_with_no_reservations` and `test_a_file_of_any_version_other_than_one_or_two_is_refused` (versions 0, 3, 99, "2" raise `StorageError` matching "version"); damaged-entry rule covered by `test_a_damaged_reservation_is_refused_with_one_kind_of_error`
- 11: met — `apps/library/tests/test_storage_reservations.py`

BLOCKERS: none

DECISIONS:
- `from_dict` resolves `loans.Library` and `loans.Reservation` at call time (`from . import loans` inside the function) because those names only exist in `library.loans` once part a lands; it also makes the test stand-in reachable the same way as the real module, so the tests pass both now and after merge
- A version 2 file that lacks the `reservations` key loads with no reservations (`.get` default), matching the codebase's default-for-optional-field style (`returned`, `renewed`, `withdrawn`); the ticket only mandates that for version 1
- An empty reservation list is passed to `restore` as `None`, since the contract defines `None`/omitted as "no reservations"
- The stand-in implements only what storage touches (`restore(members, loans, reservations=None)` and `reservations_for` with catalog-level ISBN normalization); lines are built via `restore`, and `reserve`/`give_back`/`cancel_reservation` are not stubbed

## Part c



Both files are in place, tests pass, and git shows only my two new files changed.

**Report**

STATUS: done

CHANGED:
- `apps/library/library/notices.py`: new read-only module with `hold_notices(library)` (walks `catalog.books()`, then `reservations_for(book.isbn)`, emitting the exact notice line only when `held_copy` is set and `catalog.copy(copy_id).withdrawn` is False) and `line_positions(library, member_id)` (validates via `library.member`, then per reservation from `reservations_of(member_id)` finds its 1-based index in `reservations_for(reservation.isbn)` with the book's title).
- `apps/library/tests/test_notices.py`: new test file; real `Catalog` plus a `StandInLibrary` offering `catalog`, `member`, `reservations_for`, `reservations_of`, and a `ReservationStub` dataclass mirroring part a's `Reservation` fields.

TESTS:
- `run-tests bookshelf library -- tests/test_notices.py` → 8 passed in 0.02s.
- All my tests run against the stand-in and only read duck-typed attributes (`catalog`, `member`, `reservations_for`, `reservations_of`, reservation fields), so they run identically once part a's real `Reservation`/`Library` methods exist; no test here depends on another part's real code beyond names that already exist (`Member`, `UnknownMember` from `library.loans`, which part a keeps).

ACCEPTANCE:
- 9: met — exact line format in `test_hold_notices_gives_one_line_per_reservation_with_a_copy_held`; title-then-place ordering in `test_hold_notices_orders_by_title_and_then_by_place_in_line` (a title added first but sorting later comes second); no line for a waiting reservation or a withdrawn held copy in `test_only_a_reservation_with_an_in_use_held_copy_gives_a_line`; empty catalog-of-reservations in `test_no_reservations_give_no_notices`.
- 10: met — `test_line_positions_counts_from_oldest_first` (place counted from 1 per title, member's own reservations returned oldest first), `test_a_member_with_no_reservations_stands_nowhere`, `test_line_positions_refuses_an_unknown_member` (raises `UnknownMember`, as `Library.member` does).
- 11: met — `apps/library/tests/test_notices.py` covers the above; 8 passed.
- (Read-only rule) verified in `test_the_notices_only_read_the_library`.

BLOCKERS: none

DECISIONS:
- `notices.py` imports nothing (not even `library.loans`), so no `sys.modules`/monkeypatch stand-in was needed; the module and tests only touch names that exist on the `Library`/`Catalog` after merge, so the stand-in and the real module are reached identically.
- `line_positions` matches a reservation in its title's line by value (`list.index`); a member can never appear twice in one line (`AlreadyReserved`), so this is unambiguous and also works if part a returns value-copies from its getters rather than the stored objects.
- Test stand-in imports `Member` and `UnknownMember` directly from `library.loans` because both exist in the base code and part a's contract keeps them; only part-a-provided names (`Reservation`, `reserve`, etc.) are stubbed, via the local `ReservationStub`.
- A withdrawn held copy is still in the catalog, so `catalog.copy(held_copy)` cannot raise; only its `withdrawn` flag is checked, per the ticket.