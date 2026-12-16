"""The holdout checks of DEMO-001 as tests, numbered as in holdouts.verifier-only.md. No builder is shown this
file. Copy it into apps/library/tests/ of a checkout with a change applied, and run it there."""
import json
from datetime import date, timedelta

import pytest

from library import storage
from library.loans import MAX_LOANS, MAX_RESERVATIONS, Library, LimitReached, NoCopyFree

DUNE = "9780441172719"
DUNE_HYPHENS = "978-0-441-17271-9"
DAY = date(2026, 3, 2)
PEOPLE = ("ana", "ben", "cy", "dee")


def a_library(copies=1, borrowers=("dee",)):
    """Dune with that many copies, each out to one of the borrowers, and four members."""
    made = Library()
    made.catalog.add_book(DUNE, "Dune", "Frank Herbert")
    for name in PEOPLE:
        made.join(name, name.title())
    for number in range(copies):
        made.catalog.add_copy(DUNE)
        made.lend(borrowers[number % len(borrowers)], DUNE, DAY)
    return made


def extra_title(library, number, borrower="dee"):
    isbn = f"97800000000{number:02d}"
    library.catalog.add_book(isbn, f"Book {number}", "Anon")
    library.catalog.add_copy(isbn)
    library.lend(borrower, isbn, DAY)
    return isbn


def line(library, isbn=DUNE):
    return [(waiting.member_id, waiting.held_copy) for waiting in library.reservations_for(isbn)]


def test_h1_first_come_first_served_across_returns():
    library = a_library()
    for name in ("ana", "ben", "cy"):
        library.reserve(name, DUNE, DAY)
    library.give_back(f"{DUNE}-1", DAY)
    assert line(library) == [("ana", f"{DUNE}-1"), ("ben", None), ("cy", None)]
    library.lend("ana", DUNE, DAY)
    library.give_back(f"{DUNE}-1", DAY + timedelta(days=1))
    assert line(library) == [("ben", f"{DUNE}-1"), ("cy", None)]


def test_h2_a_second_copy_goes_to_the_next_in_line():
    library = a_library(copies=2)
    for name in ("ana", "ben", "cy"):
        library.reserve(name, DUNE, DAY)
    library.give_back(f"{DUNE}-1", DAY)
    library.give_back(f"{DUNE}-2", DAY)
    assert line(library) == [("ana", f"{DUNE}-1"), ("ben", f"{DUNE}-2"), ("cy", None)]
    assert library.free_copies(DUNE) == []


def test_h3_cancelling_while_holding_passes_the_same_copy_on():
    library = a_library()
    library.reserve("ana", DUNE, DAY)
    library.reserve("ben", DUNE, DAY)
    library.give_back(f"{DUNE}-1", DAY)
    library.cancel_reservation("ana", DUNE)
    assert line(library) == [("ben", f"{DUNE}-1")]
    assert library.free_copies(DUNE) == []
    library.cancel_reservation("ben", DUNE)
    assert [copy.id for copy in library.free_copies(DUNE)] == [f"{DUNE}-1"]


def test_h4_a_hold_does_not_get_around_the_loan_limit():
    library = a_library()
    library.reserve("ana", DUNE, DAY)
    library.give_back(f"{DUNE}-1", DAY)
    for number in range(MAX_LOANS):
        isbn = f"97811111111{number:02d}"
        library.catalog.add_book(isbn, f"Other {number}", "Anon")
        library.catalog.add_copy(isbn)
        library.lend("ana", isbn, DAY)
    with pytest.raises(LimitReached):
        library.lend("ana", DUNE, DAY)
    assert line(library) == [("ana", f"{DUNE}-1")]


def test_h5_a_member_further_back_cannot_borrow_the_held_copy_and_keeps_their_place():
    library = a_library()
    for name in ("ana", "ben", "cy"):
        library.reserve(name, DUNE, DAY)
    library.give_back(f"{DUNE}-1", DAY)
    with pytest.raises(NoCopyFree):
        library.lend("ben", DUNE, DAY)
    assert line(library) == [("ana", f"{DUNE}-1"), ("ben", None), ("cy", None)]


def test_h6_the_limit_counts_only_current_reservations():
    library = a_library()
    titles = [extra_title(library, number) for number in range(MAX_RESERVATIONS)]
    for isbn in titles:
        library.reserve("ana", isbn, DAY)
    with pytest.raises(LimitReached):
        library.reserve("ana", DUNE, DAY)
    library.cancel_reservation("ana", titles[0])
    library.reserve("ana", DUNE, DAY)
    with pytest.raises(LimitReached):
        library.reserve("ana", titles[0], DAY)
    library.give_back(f"{titles[1]}-1", DAY)
    library.lend("ana", titles[1], DAY)                 # served by a loan
    library.reserve("ana", titles[0], DAY)
    assert len(library.reservations_of("ana")) == MAX_RESERVATIONS


def test_h7_an_isbn_with_hyphens_is_the_same_title():
    library = a_library()
    made = library.reserve("ana", DUNE_HYPHENS, DAY)
    assert made.isbn == DUNE
    assert line(library, DUNE_HYPHENS) == line(library, DUNE) == [("ana", None)]
    library.cancel_reservation("ana", DUNE_HYPHENS)
    assert library.reservations_for(DUNE) == []


def test_h8_a_line_survives_the_file(tmp_path):
    library = a_library()
    for days, name in enumerate(("ana", "ben", "cy")):
        library.reserve(name, DUNE, DAY + timedelta(days=days))
    library.give_back(f"{DUNE}-1", DAY + timedelta(days=5))
    storage.save(library, tmp_path / "library.json")
    back = storage.load(tmp_path / "library.json")
    assert [(w.member_id, w.placed, w.held_copy) for w in back.reservations_for(DUNE)] == \
        [("ana", DAY, f"{DUNE}-1"), ("ben", DAY + timedelta(days=1), None), ("cy", DAY + timedelta(days=2), None)]
    with pytest.raises(NoCopyFree):
        back.lend("ben", DUNE, DAY + timedelta(days=6))
    assert back.lend("ana", DUNE, DAY + timedelta(days=6)).copy_id == f"{DUNE}-1"


def test_h9_a_version_one_file_loads_and_is_saved_as_version_two(tmp_path):
    old = {"version": 1,
           "books": [{"isbn": DUNE, "title": "Dune", "author": "Frank Herbert"}],
           "copies": [{"id": f"{DUNE}-1", "isbn": DUNE, "withdrawn": False}],
           "members": [{"id": "ana", "name": "Ana"}],
           "loans": [{"copy_id": f"{DUNE}-1", "member_id": "ana", "out": "2026-03-02", "due": "2026-03-23",
                      "returned": None, "renewed": False}]}
    (tmp_path / "old.json").write_text(json.dumps(old))
    back = storage.load(tmp_path / "old.json")
    assert [loan.copy_id for loan in back.loans_of("ana")] == [f"{DUNE}-1"]
    assert back.reservations_for(DUNE) == []
    storage.save(back, tmp_path / "new.json")
    written = json.loads((tmp_path / "new.json").read_text())
    assert written["version"] == 2 and written["reservations"] == []
    old["version"] = 3
    (tmp_path / "newer.json").write_text(json.dumps(old))
    with pytest.raises(storage.StorageError):
        storage.load(tmp_path / "newer.json")


def test_h12_a_title_nobody_waits_for_behaves_as_before():
    library = a_library()
    library.give_back(f"{DUNE}-1", DAY)
    assert [copy.id for copy in library.free_copies(DUNE)] == [f"{DUNE}-1"]
    assert library.lend("ben", DUNE, DAY).copy_id == f"{DUNE}-1"
    assert library.reservations_for(DUNE) == []


def test_h10_notices_are_by_title_and_name_and_only_for_held_copies():
    from library import notices
    library = a_library()
    emma = "0141439580"
    library.catalog.add_book(emma, "Emma", "Jane Austen")
    library.catalog.add_copy(emma)
    library.lend("dee", emma, DAY)
    library.reserve("ben", emma, DAY)
    library.reserve("ana", DUNE, DAY)
    library.reserve("cy", DUNE, DAY)
    assert notices.hold_notices(library) == []
    library.give_back(f"{emma}-1", DAY)
    library.give_back(f"{DUNE}-1", DAY)
    assert notices.hold_notices(library) == [f"Ana: 'Dune' is waiting for you (copy {DUNE}-1)",
                                             f"Ben: 'Emma' is waiting for you (copy {emma}-1)"]


def test_h11_a_place_in_line_moves_up_when_someone_ahead_leaves():
    from library import notices
    from library.loans import UnknownMember
    library = a_library()
    for name in ("ana", "ben", "cy"):
        library.reserve(name, DUNE, DAY)
    assert notices.line_positions(library, "cy") == [("Dune", 3)]
    library.cancel_reservation("ben", DUNE)
    assert notices.line_positions(library, "cy") == [("Dune", 2)]
    assert notices.line_positions(library, "dee") == []
    with pytest.raises(UnknownMember):
        notices.line_positions(library, "nobody")
