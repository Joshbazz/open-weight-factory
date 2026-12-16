# DEMO-001 verification notes

## Criteria
1. reserve: NotNeeded when free copy; else new Reservation (held None), last in line.
2. MAX_RESERVATIONS limit -> LimitReached; AlreadyReserved; UnknownMember; UnknownBook.
3. Give back -> held for first in line not holding; held copy not in free_copies.
4. lend to holder lends held copy, removes reservation; others NoCopyFree; withdrawn hold dropped, place kept.
5. cancel_reservation removes; NoSuchReservation; held copy passed on or freed.
6. Several copies held at once, one per member, line order.
7. save/load round-trip; version 2.
8. v1 loads with no reservations; other versions StorageError.
9. hold_notices format/order; no line for unheld/withdrawn.
10. line_positions; UnknownMember.
11. New tests; suite passes.

## Ran
- `run-tests bookshelf library`: 70 passed.
- Gate: no test_edits, no hard/fix.
- Scenario checks below run as doctests (`--doctest-glob`).

```
>>> import json, tempfile, pathlib
>>> from datetime import date
>>> from library import storage
>>> from library.loans import *
>>> from library.notices import hold_notices, line_positions
>>> D = date(2026, 3, 2)
>>> def mk():
...     lib = Library()
...     lib.catalog.add_book("9780441172719", "Dune", "H")
...     lib.catalog.add_book("0141439580", "Emma", "A")
...     lib.catalog.add_copy("9780441172719")
...     lib.catalog.add_copy("0141439580")
...     for m in ("ana", "ben", "cy", "dee"):
...         _ = lib.join(m, m.capitalize())
...     return lib
>>> DU = "9780441172719"; EM = "0141439580"

H1
>>> lib = mk(); _ = lib.lend("dee", DU, D)
>>> for m in ("ana", "ben", "cy"): _ = lib.reserve(m, DU, D)
>>> _ = lib.give_back(DU + "-1", D)
>>> [(r.member_id, r.held_copy) for r in lib.reservations_for(DU)]
[('ana', '9780441172719-1'), ('ben', None), ('cy', None)]
>>> _ = lib.lend("ana", DU, D); _ = lib.give_back(DU + "-1", D)
>>> [(r.member_id, r.held_copy) for r in lib.reservations_for(DU)]
[('ben', '9780441172719-1'), ('cy', None)]

H2
>>> lib = mk(); c2 = lib.catalog.add_copy(DU).id
>>> _ = lib.lend("dee", DU, D); _ = lib.lend("dee", DU, D)
>>> for m in ("ana", "ben", "cy"): _ = lib.reserve(m, DU, D)
>>> _ = lib.give_back(DU + "-1", D); _ = lib.give_back(c2, D)
>>> [(r.member_id, r.held_copy) for r in lib.reservations_for(DU)]
[('ana', '9780441172719-1'), ('ben', '9780441172719-2'), ('cy', None)]

H3
>>> lib = mk(); _ = lib.lend("dee", DU, D)
>>> _ = lib.reserve("ana", DU, D); _ = lib.reserve("ben", DU, D); _ = lib.give_back(DU + "-1", D)
>>> lib.cancel_reservation("ana", DU)
>>> [(r.member_id, r.held_copy) for r in lib.reservations_for(DU)], lib.free_copies(DU)
([('ben', '9780441172719-1')], [])
>>> lib.cancel_reservation("ben", DU); [c.id for c in lib.free_copies(DU)]
['9780441172719-1']

H4
>>> lib = mk()
>>> for i in range(MAX_LOANS): _ = lib.catalog.add_book(f"97800000000{i:02d}"[:13], f"B{i}", "x")
>>> lib = mk(); isb = []
>>> for i in range(MAX_LOANS):
...     b = lib.catalog.add_book("978000000%04d" % i, f"B{i}", "x"); _ = lib.catalog.add_copy(b.isbn); isb.append(b.isbn)
>>> _ = lib.lend("dee", DU, D); _ = lib.reserve("ana", DU, D); _ = lib.give_back(DU + "-1", D)
>>> for b in isb: _ = lib.lend("ana", b, D)
>>> try: lib.lend("ana", DU, D)
... except LimitReached: print("limit")
limit
>>> [(r.member_id, r.held_copy) for r in lib.reservations_for(DU)]
[('ana', '9780441172719-1')]

H5
>>> lib = mk(); _ = lib.lend("dee", DU, D)
>>> _ = lib.reserve("ana", DU, D); _ = lib.reserve("ben", DU, D); _ = lib.give_back(DU + "-1", D)
>>> try: lib.lend("ben", DU, D)
... except NoCopyFree: print("nocopy")
nocopy
>>> line_positions(lib, "ben")
[('Dune', 2)]

H6
>>> lib = mk(); b3 = lib.catalog.add_book("9780679730939", "Moby", "M"); _ = lib.catalog.add_copy(b3.isbn)
>>> b4 = lib.catalog.add_book("9780000000099", "Four", "F"); _ = lib.catalog.add_copy(b4.isbn)
>>> for b in (DU, EM, b3.isbn, b4.isbn): _ = lib.lend("dee", b, D)
>>> for b in (DU, EM, b3.isbn): _ = lib.reserve("ana", b, D)
>>> lib.cancel_reservation("ana", EM); _ = lib.reserve("ana", b4.isbn, D)
>>> _ = lib.give_back(DU + "-1", D); _ = lib.lend("ana", DU, D); _ = lib.reserve("ana", EM, D)
>>> len(lib.reservations_of("ana"))
3

H7
>>> lib = mk(); _ = lib.lend("dee", DU, D); r = lib.reserve("ana", "978-0-441-17271-9", D)
>>> r.isbn, lib.reservations_for("978-0-441-17271-9") == lib.reservations_for(DU)
('9780441172719', True)

H8
>>> lib = mk(); _ = lib.lend("dee", DU, D)
>>> for m in ("ana", "ben", "cy"): _ = lib.reserve(m, DU, date(2026, 3, ord(m[0]) - 96))
>>> _ = lib.give_back(DU + "-1", D)
>>> p = pathlib.Path(tempfile.mkdtemp()) / "l.json"; storage.save(lib, p); back = storage.load(p)
>>> [(r.member_id, r.placed.day, r.held_copy) for r in back.reservations_for(DU)]
[('ana', 1, '9780441172719-1'), ('ben', 2, None), ('cy', 3, None)]
>>> try: back.lend("ben", DU, D)
... except NoCopyFree: print("nocopy")
nocopy
>>> back.lend("ana", DU, D).copy_id
'9780441172719-1'

H9
>>> v1 = {"version": 1, "books": [{"isbn": DU, "title": "Dune", "author": "H"}], "copies": [{"id": DU + "-1", "isbn": DU, "withdrawn": False}], "members": [{"id": "ana", "name": "Ana"}], "loans": [{"copy_id": DU + "-1", "member_id": "ana", "out": "2026-01-05", "due": "2026-01-26", "returned": None, "renewed": False}]}
>>> _ = p.write_text(json.dumps(v1)); back = storage.load(p)
>>> [l.copy_id for l in back.loans_of("ana")], back.reservations_for(DU), storage.to_dict(back)["version"]
(['9780441172719-1'], [], 2)

H10
>>> lib = mk(); lib.catalog.add_copy(DU) and None
>>> _ = lib.lend("dee", DU, D); _ = lib.lend("dee", DU, D); _ = lib.lend("dee", EM, D)
>>> _ = lib.reserve("ben", EM, D); _ = lib.reserve("ana", DU, D); _ = lib.reserve("cy", DU, D)
>>> _ = lib.give_back(EM + "-1", D); _ = lib.give_back(DU + "-1", D)
>>> hold_notices(lib)
["Ana: 'Dune' is waiting for you (copy 9780441172719-1)", "Ben: 'Emma' is waiting for you (copy 0141439580-1)"]

H11
>>> lib = mk(); _ = lib.lend("dee", DU, D)
>>> for m in ("ana", "ben", "cy"): _ = lib.reserve(m, DU, D)
>>> line_positions(lib, "cy"); lib.cancel_reservation("ben", DU); line_positions(lib, "cy"); line_positions(lib, "dee")
[('Dune', 3)]
[('Dune', 2)]
[]
>>> try: line_positions(lib, "zz")
... except UnknownMember: print("unknown")
unknown

H12
>>> lib = mk(); _ = lib.lend("dee", DU, D); _ = lib.give_back(DU + "-1", D); [c.id for c in lib.free_copies(DU)]
['9780441172719-1']

```

## Result
All scenario doctests pass (H1-H12). Full suite 70 passed. Existing tests untouched (gate test_edits empty).
Notes (non-blocking): a waiting member who borrows a non-held free copy (e.g. a copy added via add_copy while
people wait, or after their withdrawn hold is dropped) keeps their reservation; ticket does not specify otherwise.
Verdict: pass.
