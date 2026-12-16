"""Who has what: members, and the loans of copies to them.

Every method that depends on the day takes `today` as an argument. Nothing here reads the clock, so a test can
say what day it is.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

from .catalog import Catalog, Copy

LOAN_DAYS = 21              # how long a loan lasts
MAX_LOANS = 5               # how many copies one member may have out at once
FINE_PER_DAY = 10           # cents for each day a copy is late
MAX_FINE = 500              # cents: a fine never grows past this


class LibraryError(Exception):
    """Something asked of the library that its rules do not allow."""


class UnknownMember(LibraryError):
    pass


class NoCopyFree(LibraryError):
    """Every copy of the book is out (or withdrawn)."""


class LimitReached(LibraryError):
    """The member already has as many as one member may have."""


class NotOnLoan(LibraryError):
    pass


class CannotRenew(LibraryError):
    pass


@dataclass(frozen=True)
class Member:
    id: str
    name: str


@dataclass
class Loan:
    copy_id: str
    member_id: str
    out: date
    due: date
    returned: Optional[date] = None
    renewed: bool = False

    @property
    def open(self) -> bool:
        return self.returned is None


class Library:
    def __init__(self, catalog: Optional[Catalog] = None) -> None:
        self.catalog = catalog or Catalog()
        self._members: dict[str, Member] = {}
        self._loans: list[Loan] = []            # every loan there has been, oldest first

    # ------------------------------------------------------------------------------------------------- members

    def join(self, member_id: str, name: str) -> Member:
        if member_id in self._members:
            raise LibraryError(f"there is already a member {member_id}")
        member = Member(member_id, name.strip())
        self._members[member_id] = member
        return member

    def member(self, member_id: str) -> Member:
        try:
            return self._members[member_id]
        except KeyError:
            raise UnknownMember(member_id) from None

    def members(self) -> list[Member]:
        return list(self._members.values())

    # --------------------------------------------------------------------------------------------------- loans

    def free_copies(self, isbn: str) -> list[Copy]:
        """The copies of a book that can be lent now: in use and not out."""
        out = {loan.copy_id for loan in self._loans if loan.open}
        return [copy for copy in self.catalog.copies_of(isbn) if copy.id not in out]

    def lend(self, member_id: str, isbn: str, today: date) -> Loan:
        """Lend the member a copy of the book: the first free one. Due LOAN_DAYS later."""
        member = self.member(member_id)
        if len(self.loans_of(member.id)) >= MAX_LOANS:
            raise LimitReached(f"{member.id} already has {MAX_LOANS} copies out")
        free = self.free_copies(isbn)
        if not free:
            raise NoCopyFree(isbn)
        loan = Loan(free[0].id, member.id, out=today, due=today + timedelta(days=LOAN_DAYS))
        self._loans.append(loan)
        return loan

    def give_back(self, copy_id: str, today: date) -> Loan:
        """The copy is back. -> its loan, now closed."""
        loan = self._open_loan(copy_id)
        loan.returned = today
        return loan

    def renew(self, copy_id: str, today: date) -> Loan:
        """LOAN_DAYS more, counted from today. Once per loan, and not when the copy is already late."""
        loan = self._open_loan(copy_id)
        if loan.renewed:
            raise CannotRenew(f"{copy_id} was renewed already")
        if today > loan.due:
            raise CannotRenew(f"{copy_id} was due {loan.due.isoformat()}")
        loan.due = today + timedelta(days=LOAN_DAYS)
        loan.renewed = True
        return loan

    def loans_of(self, member_id: str) -> list[Loan]:
        """What the member has out now, oldest first."""
        member = self.member(member_id)
        return [loan for loan in self._loans if loan.open and loan.member_id == member.id]

    def overdue(self, today: date) -> list[Loan]:
        """The open loans that are past their day, the longest overdue first."""
        late = [loan for loan in self._loans if loan.open and today > loan.due]
        return sorted(late, key=lambda loan: loan.due)

    def fine(self, loan: Loan, today: date) -> int:
        """Cents owed on a loan: FINE_PER_DAY for each day past its due day, up to MAX_FINE. A returned loan is
        counted to the day it came back."""
        until = loan.returned or today
        days_late = max(0, (until - loan.due).days)
        return min(MAX_FINE, days_late * FINE_PER_DAY)

    def history(self) -> list[Loan]:
        """Every loan there has been, open or closed, oldest first."""
        return list(self._loans)

    def restore(self, members: list[Member], loans: list[Loan]) -> None:
        """Put back what a saved file held. Only storage calls this."""
        self._members = {member.id: member for member in members}
        self._loans = list(loans)

    def _open_loan(self, copy_id: str) -> Loan:
        self.catalog.copy(copy_id)
        for loan in self._loans:
            if loan.open and loan.copy_id == copy_id:
                return loan
        raise NotOnLoan(copy_id)
