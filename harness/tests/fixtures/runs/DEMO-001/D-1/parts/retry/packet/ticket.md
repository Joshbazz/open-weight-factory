# DEMO-001: Reservations: a member can wait in line for a title when every copy is out

Status: Ready
Attachments (in /ticket/inputs/): none

**What:** In `apps/library`, a member can reserve a title that has no free copy. When a copy of that title comes back it is held for the member at the front of the line, and nobody else can borrow it. Reservations are saved and read back with the rest of the library, and a new module says who should be told a copy is waiting and where each member stands in line.

**Why:** Today `Library.lend` raises `NoCopyFree` and that is the end of it: whoever asks first after a copy is returned gets it, however long someone else has been waiting.

**Technical notes:**

* `library/loans.py` gets the behaviour. New names, all importable from `library.loans`:
  * `Reservation`, a dataclass with `member_id: str`, `isbn: str`, `placed: date` and `held_copy: Optional[str] = None` (the id of the copy being held for this member, or `None` while they are still waiting).
  * `Library.reserve(member_id, isbn, today) -> Reservation`
  * `Library.cancel_reservation(member_id, isbn) -> None`
  * `Library.reservations_for(isbn) -> list[Reservation]`, in line order (first to be served first).
  * `Library.reservations_of(member_id) -> list[Reservation]`, oldest first.
  * Errors, each a `LibraryError`: `NotNeeded`, `AlreadyReserved`, `NoSuchReservation`. The existing `LimitReached` and `NoCopyFree` are reused.
  * `MAX_RESERVATIONS = 3`.
* `isbn` is accepted in any form `Catalog.book` accepts, and is kept on the `Reservation` in the catalog's clean form.
* `library/storage.py` saves and loads reservations. The file's `version` becomes `2`, with a new top-level list `reservations` whose items have `member_id`, `isbn`, `placed` (ISO date) and `held_copy`. A version `1` file still loads, with no reservations. Any other version is still refused.
* A withdrawn copy is never lent, held or not. A copy that is given back or passed on after a cancellation is held for the next member only if it is still in use. If the copy held for a member has been withdrawn since (`Catalog.withdraw_copy`), `lend` drops the hold (`held_copy` back to `None`; the member keeps their place in line) and goes on as it would for a member with no copy held.
* `library/notices.py` is a new module that only reads a `Library`, through the names above and the catalog. It has two functions:
  * `hold_notices(library) -> list[str]`
  * `line_positions(library, member_id) -> list[tuple[str, int]]`
* Nothing reads the clock: the day is always the `today` argument, as everywhere else in this app.
* Standard library only. Do not change the behaviour of anything that has no reservation involved: every existing test passes unchanged.

**Acceptance criteria:**

1. `reserve` on a title with at least one free copy raises `NotNeeded`; the member should just borrow it. With no free copy it returns the new `Reservation` (`held_copy` is `None`) and the member is last in `reservations_for(isbn)`.
2. A member may have at most `MAX_RESERVATIONS` reservations at once; one more raises `LimitReached`. A second reservation by the same member for a title they already have reserved raises `AlreadyReserved`. An unknown member raises `UnknownMember` and an unknown title `UnknownBook`.
3. When a copy is given back and its title has members waiting, the copy is held for the first member in line who is not already holding one: that reservation's `held_copy` is the copy's id. A held copy is not in `free_copies(isbn)`.
4. `lend` to the member a copy is held for lends that copy and removes their reservation. `lend` to anyone else, while every copy of the title that is not out is held for others, raises `NoCopyFree`. A held copy that has since been withdrawn is not lent: the hold is dropped, the member keeps their place, and `lend` goes on as if no copy were held for them.
5. `cancel_reservation` removes the member's reservation for the title and raises `NoSuchReservation` when there is none. If a copy was being held for them, it is held for the next member in line who is not already holding one, or is free when nobody else is waiting.
6. A title with several copies can have several held at once, one per waiting member, in line order.
7. `storage.save` then `storage.load` gives back the same reservations in the same line order, with their `placed` day and `held_copy`. `storage.to_dict(library)["version"]` is `2`.
8. A version `1` file (no `reservations` key) loads as a library with no reservations; a file of any version other than `1` or `2` raises `StorageError`.
9. `notices.hold_notices(library)` returns one line for every reservation that has a copy held, exactly `<member name>: '<title>' is waiting for you (copy <copy id>)`. Lines are ordered by title as `Catalog.books()` orders them, and within a title by place in line. A reservation with no copy held, or whose held copy has been withdrawn, gives no line.
10. `notices.line_positions(library, member_id)` returns, for each of the member's reservations oldest first, `(title, place)` where `place` counts from 1 in that title's line. An unknown member raises `UnknownMember`.
11. New tests cover the above in `apps/library/tests/`, and the whole suite passes.
