import pytest

from library.catalog import Catalog, CatalogError, UnknownBook, UnknownCopy, clean_isbn

DUNE = "978-0-441-17271-9"
EMMA = "0141439580"


@pytest.fixture
def catalog():
    made = Catalog()
    made.add_book(DUNE, "Dune", "Frank Herbert")
    made.add_book(EMMA, "Emma", "Jane Austen")
    return made


def test_an_isbn_is_kept_as_digits():
    assert clean_isbn(DUNE) == "9780441172719"
    assert clean_isbn("0 8044 2957 x") == "080442957X"


@pytest.mark.parametrize("text", ["", "12345", "97804411727190", "97804X1172719", "abcdefghij"])
def test_what_is_not_an_isbn_is_refused(text):
    with pytest.raises(ValueError):
        clean_isbn(text)


def test_a_book_is_found_by_its_isbn_however_it_is_written(catalog):
    assert catalog.book("9780441172719").title == "Dune"
    assert catalog.book(DUNE).author == "Frank Herbert"


def test_a_book_is_added_once(catalog):
    with pytest.raises(CatalogError):
        catalog.add_book("9780441172719", "Dune again", "Someone")


def test_a_book_needs_a_title(catalog):
    with pytest.raises(ValueError):
        catalog.add_book("9780141439518", "   ", "Jane Austen")


def test_a_book_that_is_not_there(catalog):
    with pytest.raises(UnknownBook):
        catalog.book("9780141439518")
    with pytest.raises(UnknownBook):
        catalog.book("not an isbn")


def test_copies_are_numbered_per_book(catalog):
    first, second = catalog.add_copy(DUNE), catalog.add_copy(DUNE)
    other = catalog.add_copy(EMMA)
    assert (first.id, second.id, other.id) == ("9780441172719-1", "9780441172719-2", "0141439580-1")
    assert [copy.id for copy in catalog.copies_of(DUNE)] == [first.id, second.id]


def test_a_withdrawn_copy_is_no_longer_a_copy_of_the_book_and_its_number_is_not_used_again(catalog):
    first = catalog.add_copy(DUNE)
    catalog.withdraw_copy(first.id)
    assert catalog.copies_of(DUNE) == []
    assert catalog.add_copy(DUNE).id == "9780441172719-2"
    assert len(catalog.all_copies()) == 2


def test_a_copy_that_is_not_there(catalog):
    with pytest.raises(UnknownCopy):
        catalog.copy("9780441172719-9")


def test_books_are_listed_by_title(catalog):
    catalog.add_book("9780141439518", "Pride and Prejudice", "Jane Austen")
    assert [book.title for book in catalog.books()] == ["Dune", "Emma", "Pride and Prejudice"]


def test_search_wants_every_word_in_the_title_or_the_author(catalog):
    catalog.add_book("9780141439518", "Pride and Prejudice", "Jane Austen")
    assert [book.title for book in catalog.search("austen")] == ["Emma", "Pride and Prejudice"]
    assert [book.title for book in catalog.search("JANE pride")] == ["Pride and Prejudice"]
    assert catalog.search("herbert austen") == []
    assert catalog.search("   ") == []
