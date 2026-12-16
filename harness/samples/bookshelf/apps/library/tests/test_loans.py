from datetime import date, timedelta

import pytest

from library.catalog import UnknownCopy
from library.loans import (FINE_PER_DAY, LOAN_DAYS, MAX_FINE, MAX_LOANS, CannotRenew, Library, LibraryError,
                           LimitReached, NoCopyFree, NotOnLoan, UnknownMember)

DUNE = "9780441172719"
EMMA = "0141439580"
DAY = date(2026, 3, 2)


@pytest.fixture
def library():
    made = Library()
    made.catalog.add_book(DUNE, "Dune", "Frank Herbert")
    made.catalog.add_book(EMMA, "Emma", "Jane Austen")
    made.catalog.add_copy(DUNE)
    made.catalog.add_copy(DUNE)
    made.catalog.add_copy(EMMA)
    made.join("ana", "Ana")
    made.join("ben", "Ben")
    return made


def test_a_member_joins_once(library):
    assert library.member("ana").name == "Ana"
    with pytest.raises(LibraryError):
        library.join("ana", "Another Ana")
    with pytest.raises(UnknownMember):
        library.member("cy")


def test_a_loan_takes_the_first_free_copy_and_is_due_three_weeks_on(library):
    loan = library.lend("ana", DUNE, DAY)
    assert (loan.copy_id, loan.member_id, loan.out) == (f"{DUNE}-1", "ana", DAY)
    assert loan.due == DAY + timedelta(days=LOAN_DAYS)
    assert [copy.id for copy in library.free_copies(DUNE)] == [f"{DUNE}-2"]


def test_when_every_copy_is_out_there_is_none_to_lend(library):
    library.lend("ana", EMMA, DAY)
    with pytest.raises(NoCopyFree):
        library.lend("ben", EMMA, DAY)


def test_a_withdrawn_copy_is_not_lent(library):
    library.catalog.withdraw_copy(f"{EMMA}-1")
    with pytest.raises(NoCopyFree):
        library.lend("ana", EMMA, DAY)


def test_only_a_member_borrows(library):
    with pytest.raises(UnknownMember):
        library.lend("cy", DUNE, DAY)


def test_a_member_has_at_most_five_out(library):
    for number in range(MAX_LOANS):
        isbn = f"97800000000{number:02d}"
        library.catalog.add_book(isbn, f"Book {number}", "Anon")
        library.catalog.add_copy(isbn)
        library.lend("ana", isbn, DAY)
    with pytest.raises(LimitReached):
        library.lend("ana", DUNE, DAY)
    assert len(library.loans_of("ana")) == MAX_LOANS


def test_a_copy_given_back_is_free_again(library):
    library.lend("ana", EMMA, DAY)
    closed = library.give_back(f"{EMMA}-1", DAY + timedelta(days=3))
    assert closed.returned == DAY + timedelta(days=3) and not closed.open
    assert library.loans_of("ana") == []
    assert library.lend("ben", EMMA, DAY + timedelta(days=3)).copy_id == f"{EMMA}-1"


def test_only_a_copy_that_is_out_can_come_back(library):
    with pytest.raises(NotOnLoan):
        library.give_back(f"{EMMA}-1", DAY)
    with pytest.raises(UnknownCopy):
        library.give_back("no-such-copy", DAY)


def test_a_loan_is_renewed_once_from_the_day_it_is_asked(library):
    library.lend("ana", EMMA, DAY)
    renewed = library.renew(f"{EMMA}-1", DAY + timedelta(days=10))
    assert renewed.due == DAY + timedelta(days=10 + LOAN_DAYS)
    with pytest.raises(CannotRenew):
        library.renew(f"{EMMA}-1", DAY + timedelta(days=11))


def test_a_late_loan_is_not_renewed(library):
    loan = library.lend("ana", EMMA, DAY)
    with pytest.raises(CannotRenew):
        library.renew(f"{EMMA}-1", loan.due + timedelta(days=1))
    assert library.renew(f"{EMMA}-1", loan.due).renewed


def test_overdue_loans_are_listed_longest_overdue_first(library):
    first = library.lend("ana", EMMA, DAY)
    second = library.lend("ben", DUNE, DAY + timedelta(days=2))
    assert library.overdue(first.due) == []
    assert library.overdue(first.due + timedelta(days=1)) == [first]
    assert library.overdue(second.due + timedelta(days=1)) == [first, second]


def test_a_fine_grows_by_the_day_up_to_its_cap(library):
    loan = library.lend("ana", EMMA, DAY)
    assert library.fine(loan, loan.due) == 0
    assert library.fine(loan, loan.due + timedelta(days=4)) == 4 * FINE_PER_DAY
    assert library.fine(loan, loan.due + timedelta(days=400)) == MAX_FINE


def test_a_fine_stops_growing_when_the_copy_is_back(library):
    loan = library.lend("ana", EMMA, DAY)
    library.give_back(loan.copy_id, loan.due + timedelta(days=2))
    assert library.fine(loan, loan.due + timedelta(days=30)) == 2 * FINE_PER_DAY


def test_the_history_keeps_closed_loans(library):
    library.lend("ana", EMMA, DAY)
    library.give_back(f"{EMMA}-1", DAY)
    library.lend("ben", EMMA, DAY)
    assert [(loan.member_id, loan.open) for loan in library.history()] == [("ana", False), ("ben", True)]
