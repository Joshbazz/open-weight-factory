"""What the library owns: books, and the copies of each book.

A book is a title, known by its ISBN. A copy is one physical item of a book. The library lends copies, not books:
it can own three copies of one book and none of another.
"""
from __future__ import annotations

from dataclasses import dataclass


class CatalogError(Exception):
    """Something asked of the catalog that it cannot do."""


class UnknownBook(CatalogError):
    pass


class UnknownCopy(CatalogError):
    pass


@dataclass(frozen=True)
class Book:
    isbn: str
    title: str
    author: str


@dataclass
class Copy:
    id: str                     # "<isbn>-<n>": the second copy of a book is "<isbn>-2"
    isbn: str
    withdrawn: bool = False     # taken out of use (lost, damaged). A withdrawn copy is never lent again.


def clean_isbn(text: str) -> str:
    """An ISBN as the catalog keeps it: digits only (a final X is allowed in the ten-digit form), 10 or 13 long.
    Hyphens and spaces are dropped. Anything else is a ValueError."""
    digits = text.replace("-", "").replace(" ", "").upper()
    ten = len(digits) == 10 and digits[:9].isdigit() and (digits[9].isdigit() or digits[9] == "X")
    thirteen = len(digits) == 13 and digits.isdigit()
    if not (ten or thirteen):
        raise ValueError(f"not an ISBN: {text!r}")
    return digits


class Catalog:
    def __init__(self) -> None:
        self._books: dict[str, Book] = {}
        self._copies: dict[str, Copy] = {}
        self._made: dict[str, int] = {}         # how many copies of each book were ever added: ids are not reused

    def add_book(self, isbn: str, title: str, author: str) -> Book:
        isbn = clean_isbn(isbn)
        if isbn in self._books:
            raise CatalogError(f"{isbn} is already in the catalog")
        if not title.strip():
            raise ValueError("a book needs a title")
        book = Book(isbn, title.strip(), author.strip())
        self._books[isbn] = book
        self._made[isbn] = 0
        return book

    def add_copy(self, isbn: str) -> Copy:
        book = self.book(isbn)
        self._made[book.isbn] += 1
        copy = Copy(f"{book.isbn}-{self._made[book.isbn]}", book.isbn)
        self._copies[copy.id] = copy
        return copy

    def withdraw_copy(self, copy_id: str) -> Copy:
        copy = self.copy(copy_id)
        copy.withdrawn = True
        return copy

    def book(self, isbn: str) -> Book:
        try:
            return self._books[clean_isbn(isbn)]
        except (KeyError, ValueError):
            raise UnknownBook(isbn) from None

    def copy(self, copy_id: str) -> Copy:
        try:
            return self._copies[copy_id]
        except KeyError:
            raise UnknownCopy(copy_id) from None

    def books(self) -> list[Book]:
        """Every book, by title."""
        return sorted(self._books.values(), key=lambda book: (book.title.lower(), book.isbn))

    def copies_of(self, isbn: str) -> list[Copy]:
        """The copies of a book that are in use, in the order they were added."""
        book = self.book(isbn)
        mine = [copy for copy in self._copies.values() if copy.isbn == book.isbn and not copy.withdrawn]
        return sorted(mine, key=lambda copy: int(copy.id.rsplit("-", 1)[1]))

    def all_copies(self) -> list[Copy]:
        """Every copy ever added, withdrawn ones too."""
        return list(self._copies.values())

    def search(self, words: str) -> list[Book]:
        """The books whose title or author has every one of the words, whatever their case."""
        wanted = words.lower().split()
        if not wanted:
            return []
        return [book for book in self.books()
                if all(word in f"{book.title} {book.author}".lower() for word in wanted)]

    def restore(self, books: list[Book], copies: list[Copy]) -> None:
        """Put back what a saved file held. Only storage calls this."""
        self._books = {book.isbn: book for book in books}
        self._copies = {copy.id: copy for copy in copies}
        self._made = {book.isbn: 0 for book in books}
        for copy in copies:
            number = int(copy.id.rsplit("-", 1)[1])
            self._made[copy.isbn] = max(self._made.get(copy.isbn, 0), number)
