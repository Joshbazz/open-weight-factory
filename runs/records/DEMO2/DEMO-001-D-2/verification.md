# DEMO-001 verification notes

Bash (and so `run-tests`) was denied in this session; evidence is from reading code + review/junit/after-bookshelf-library.xml
(69 tests, 0 failures) + gates.json (hard/fix empty, no test_edits, no new failures).

## Criteria
1. reserve NotNeeded / appended last — loans.py reserve; tests test_reserving_a_title_that_has_a_free_copy_is_not_needed, test_reserve_with_no_free_copy_joins_the_end_of_the_line. MET
2. MAX_RESERVATIONS, AlreadyReserved, UnknownMember, UnknownBook — reserve(); tests a_member_waits_in_at_most_three_lines, a_second_reservation..., reserving_checks_the_member_and_the_title. MET
3. give_back holds for first not-holding member; held not free — _hold_for_next, free_copies; test_a_copy_given_back_is_held_for_the_first_waiting_member. MET
4. lend held copy removes reservation; others NoCopyFree; withdrawn hold dropped — lend/_held_for; tests lend_gives..., no_copy_free_when_every_in_use_copy_is_held, withdrawn tests. MET
5. cancel passes on / frees / NoSuchReservation — cancel_reservation; tests cancelling_*. MET
6. several held per title in order — test_a_title_with_several_copies_has_several_held_in_line_order. MET
7. save/load round trip, version 2 — storage.py; tests reservations_come_back..., round_trip_keeps... MET
8. v1 loads, others refused — LEGACY_VERSIONS; tests version_one..., any_other_version_is_refused. MET
9. hold_notices — notices.py correct by reading; tests run only against a StandInLibrary fake (see finding). MET (code), test weak
10. line_positions — same. MET (code), test weak
11. new tests, suite passes — junit 69/69. MET, with test-quality finding.

## Findings
- tests/test_notices.py: builds its own Reservation dataclass and StandInLibrary subclass that overrides reservations_for/reservations_of,
  with docstrings saying the real methods are "not present yet". The notices module is never tested against the real Library
  (reserve/give_back/withdraw/cancel). should_fix.
- note: a waiting member with no hold who borrows a free copy of that title (e.g. after a withdrawn hold is dropped) keeps the
  reservation; ticket wording ("keeps their place") allows it; builder's test asserts it.
- note: storage version check `in (2, 1)` also accepts `True`/`1.0` — same as before (`!= 1`), pre-existing.

## Holdouts (by reading)
H1 pass, H2 pass, H3 pass, H4 pass (limit checked before hold is touched), H5 pass, H6 pass, H7 pass, H8 pass, H9 pass,
H10 pass (books() sorts by title, member name used), H11 pass, H12 pass (no reservations -> _hold_for_next no-op; no test edits).
