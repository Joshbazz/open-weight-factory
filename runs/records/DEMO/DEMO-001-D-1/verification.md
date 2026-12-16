# Verification notes: DEMO-001

## Criteria
1. reserve: NotNeeded with free copy; else new Reservation, held None, last in line.
2. MAX_RESERVATIONS limit -> LimitReached; AlreadyReserved; UnknownMember; UnknownBook.
3. Give back -> held for first in line not already holding; held copy not in free_copies.
4. lend to holder lends that copy, removes reservation; others NoCopyFree; withdrawn hold dropped.
5. cancel_reservation removes / NoSuchReservation; held copy passes on or is freed.
6. Several copies held at once, one per waiter, in line order.
7. save/load round-trip; version 2.
8. v1 loads w/o reservations; other versions StorageError.
9. hold_notices format/order/exclusions.
10. line_positions; UnknownMember.
11. New tests; suite passes.

## Runs
- Full suite with change: 78 passed.
- Doctest below (real Library, real storage) run via
  `run-tests bookshelf library -- --doctest-glob=*.md ../../.loop/verification.md`

Result: doctest passed (1 passed). All holdout checks H1-H12 pass against the real code.

## Findings
- tests/test_storage_reservations.py swaps library.loans for a stand-in module whose Library/Reservation
  are test-local; test_notices.py uses a StandInLibrary. No test in the repo round-trips the real Library
  through storage or runs notices over the real Library. storage.from_dict does `from . import loans`
  inside the function only so the stub can be swapped in (comment says so) -- a test seam in prod code.
- Verdict: fix (one should_fix); behaviour itself is correct.

## Checks against the real Library

>>> from datetime import date
>>> from library.loans import *
>>> from library import storage, notices
>>> from library.loans import Library, MAX_LOANS
>>> D = date(2026, 3, 2)
>>> def mk():
...     lib = Library()
...     lib.catalog.add_book("9780441172719", "Dune", "FH")
...     lib.catalog.add_book("0141439580", "Emma", "JA")
...     lib.catalog.add_copy("9780441172719"); lib.catalog.add_copy("0141439580")
...     for m in ["ana", "ben", "cy", "dan", "zed"]:
...         lib.join(m, m.capitalize())
...     return lib
>>> DUNE = "9780441172719"; EMMA = "0141439580"

H1 first-come across several returns
>>> lib = mk(); _ = lib.lend("zed", DUNE, D)
>>> for m in ["ana", "ben", "cy"]: _ = lib.reserve(m, DUNE, D)
>>> _ = lib.give_back(DUNE + "-1", D)
>>> [(r.member_id, r.held_copy) for r in lib.reservations_for(DUNE)]
[('ana', '9780441172719-1'), ('ben', None), ('cy', None)]
>>> lib.lend("ana", DUNE, D).copy_id
'9780441172719-1'
>>> _ = lib.give_back(DUNE + "-1", D)
>>> [(r.member_id, r.held_copy) for r in lib.reservations_for(DUNE)]
[('ben', '9780441172719-1'), ('cy', None)]

H5 waiting member asks to lend -> NoCopyFree, keeps place
>>> lib.lend("cy", DUNE, D)
Traceback (most recent call last):
...
library.loans.NoCopyFree: 9780441172719
>>> [r.member_id for r in lib.reservations_for(DUNE)]
['ben', 'cy']

H11 positions
>>> notices.line_positions(lib, "cy")
[('Dune', 2)]
>>> notices.line_positions(lib, "dan")
[]

H3 cancel while holding
>>> lib.cancel_reservation("ben", DUNE)
>>> [(r.member_id, r.held_copy) for r in lib.reservations_for(DUNE)], lib.free_copies(DUNE)
([('cy', '9780441172719-1')], [])
>>> lib.cancel_reservation("cy", DUNE)
>>> [c.id for c in lib.free_copies(DUNE)]
['9780441172719-1']

H2 second copy goes to next in line
>>> lib = mk(); lib.catalog.add_copy(DUNE).id
'9780441172719-2'
>>> _ = lib.lend("zed", DUNE, D); _ = lib.lend("dan", DUNE, D)
>>> for m in ["ana", "ben", "cy"]: _ = lib.reserve(m, DUNE, D)
>>> _ = lib.give_back(DUNE + "-1", D); _ = lib.give_back(DUNE + "-2", D)
>>> [(r.member_id, r.held_copy) for r in lib.reservations_for(DUNE)]
[('ana', '9780441172719-1'), ('ben', '9780441172719-2'), ('cy', None)]

H8 save/load mid-line
>>> import tempfile, pathlib
>>> p = pathlib.Path(tempfile.mkdtemp()) / "l.json"
>>> storage.save(lib, p); back = storage.load(p)
>>> [(r.member_id, r.placed, r.held_copy) for r in back.reservations_for(DUNE)] == [(r.member_id, r.placed, r.held_copy) for r in lib.reservations_for(DUNE)]
True
>>> back.lend("cy", DUNE, D)
Traceback (most recent call last):
...
library.loans.NoCopyFree: 9780441172719
>>> back.lend("ana", DUNE, D).copy_id
'9780441172719-1'

H4 loan limit through a hold
>>> lib = mk(); _ = lib.lend("zed", DUNE, D); _ = lib.reserve("ana", DUNE, D); _ = lib.give_back(DUNE + "-1", D)
>>> for i in range(MAX_LOANS):
...     isbn = "97800000000%02d" % i; _ = lib.catalog.add_book(isbn, "B%d" % i, "x"); _ = lib.catalog.add_copy(isbn); _ = lib.lend("ana", isbn, D)
>>> lib.lend("ana", DUNE, D)
Traceback (most recent call last):
...
library.loans.LimitReached: ana already has 5 copies out
>>> [(r.member_id, r.held_copy) for r in lib.reservations_for(DUNE)]
[('ana', '9780441172719-1')]

H6 limit counts current reservations
>>> lib = mk()
>>> for i in range(4):
...     isbn = "97811111111%02d" % i; _ = lib.catalog.add_book(isbn, "C%d" % i, "x"); _ = lib.catalog.add_copy(isbn); _ = lib.lend("zed", isbn, D)
>>> for i in range(3): _ = lib.reserve("ana", "97811111111%02d" % i, D)
>>> lib.cancel_reservation("ana", "9781111111100")
>>> lib.reserve("ana", "9781111111103", D).isbn
'9781111111103'
>>> _ = lib.give_back("9781111111101-1", D); _ = lib.lend("ana", "9781111111101", D)
>>> lib.reserve("ana", "9781111111100", D).isbn
'9781111111100'

H7 hyphens
>>> lib = mk(); _ = lib.lend("zed", DUNE, D)
>>> lib.reserve("ana", "978-0-441-17271-9", D).isbn
'9780441172719'
>>> lib.reservations_for("978-0-441-17271-9") == lib.reservations_for(DUNE) != []
True

H9 version 1 file
>>> d = storage.to_dict(lib); d["version"] = 1; del d["reservations"]
>>> import json; _ = p.write_text(json.dumps(d)); v1 = storage.load(p)
>>> [(l.copy_id, l.member_id) for l in v1.history()], v1.reservations_for(DUNE), v1.reservations_for(EMMA)
([('9780441172719-1', 'zed')], [], [])
>>> storage.to_dict(v1)["version"]
2

H10 notices
>>> lib = mk(); _ = lib.lend("zed", DUNE, D); _ = lib.lend("zed", EMMA, D)
>>> _ = lib.reserve("ben", EMMA, D); _ = lib.reserve("ana", DUNE, D); _ = lib.reserve("cy", DUNE, D)
>>> _ = lib.give_back(EMMA + "-1", D); _ = lib.give_back(DUNE + "-1", D)
>>> notices.hold_notices(lib)
["Ana: 'Dune' is waiting for you (copy 9780441172719-1)", "Ben: 'Emma' is waiting for you (copy 0141439580-1)"]

H11 moves up; unknown member
>>> lib = mk(); _ = lib.lend("zed", DUNE, D)
>>> for m in ["ana", "ben", "cy"]: _ = lib.reserve(m, DUNE, D)
>>> notices.line_positions(lib, "cy")
[('Dune', 3)]
>>> lib.cancel_reservation("ben", DUNE); notices.line_positions(lib, "cy")
[('Dune', 2)]
>>> notices.line_positions(lib, "ghost")
Traceback (most recent call last):
...
library.loans.UnknownMember: ghost

H12 no reservations -> free at once
>>> lib = mk(); _ = lib.lend("zed", DUNE, D); _ = lib.give_back(DUNE + "-1", D)
>>> [c.id for c in lib.free_copies(DUNE)]
['9780441172719-1']

Withdrawn held copy: notices skip it
>>> lib = mk(); _ = lib.lend("zed", DUNE, D); _ = lib.reserve("ana", DUNE, D); _ = lib.give_back(DUNE + "-1", D)
>>> _ = lib.catalog.withdraw_copy(DUNE + "-1"); notices.hold_notices(lib)
[]
