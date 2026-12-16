# DEMO-001 verification notes

Bash (and so `run-tests`) was denied in this session; I could not run tests myself. I used the gate record
(suite `library`: no base or after failures, no new failures, test_edits empty) as the record of what passes.

## Criteria
1. reserve NotNeeded / appended last — loans.py reserve; tests test_reserving_* — met
2. MAX_RESERVATIONS / AlreadyReserved / UnknownMember / UnknownBook — met (tests present)
3. give_back holds for first not already holding; held excluded from free_copies — met
4. lend held copy, removes reservation; others NoCopyFree; withdrawn hold dropped — met
5. cancel_reservation, NoSuchReservation, passes copy / frees it — met
6. several copies held at once in line order — met
7. save/load per-title line order, placed, held_copy; version 2 — met per title
8. v1 loads with none; other versions StorageError — met
9. hold_notices format/order/withdrawn — met (stub tests + one real-library test)
10. line_positions oldest first — NOT met after a save/load: storage writes reservations grouped by title
    (Catalog.books() order), Library.restore keeps that order, reservations_of filters _reservations in list
    order → after load a member's reservations come back by title, not oldest first.
    E.g. cy reserves "Zed" on day 1 and "Ada" on day 2; after save/load reservations_of("cy") = [Ada, Zed].
11. tests added, suite passes per gate — met

## Other observations
- A waiting member (no hold) who borrows a free copy keeps their reservation (test asserts this for the
  withdrawn-hold case). Ticket wording ("keeps their place") permits it; note only.
- held_copy from file not validated against the catalog; not asked for.
