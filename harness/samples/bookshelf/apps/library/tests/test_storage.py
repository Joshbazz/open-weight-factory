import json
from datetime import date, timedelta

import pytest

from library import storage
from library.loans import Library

DUNE = "9780441172719"
DAY = date(2026, 3, 2)


@pytest.fixture
def library():
    made = Library()
    made.catalog.add_book(DUNE, "Dune", "Frank Herbert")
    made.catalog.add_copy(DUNE)
    made.catalog.add_copy(DUNE)
    made.catalog.withdraw_copy(f"{DUNE}-2")
    made.join("ana", "Ana")
    made.lend("ana", DUNE, DAY)
    made.renew(f"{DUNE}-1", DAY + timedelta(days=1))
    return made


def test_a_library_comes_back_from_its_file_as_it_was(library, tmp_path):
    file = tmp_path / "library.json"
    storage.save(library, file)
    back = storage.load(file)
    assert storage.to_dict(back) == storage.to_dict(library)
    loan = back.loans_of("ana")[0]
    assert (loan.out, loan.due, loan.renewed) == (DAY, DAY + timedelta(days=22), True)
    assert back.free_copies(DUNE) == []


def test_copy_numbers_go_on_from_where_they_were(library, tmp_path):
    storage.save(library, tmp_path / "library.json")
    back = storage.load(tmp_path / "library.json")
    assert back.catalog.add_copy(DUNE).id == f"{DUNE}-3"


def test_saving_leaves_no_part_file_behind(library, tmp_path):
    storage.save(library, tmp_path / "library.json")
    storage.save(library, tmp_path / "library.json")
    assert [file.name for file in tmp_path.iterdir()] == ["library.json"]


def test_a_file_of_another_version_is_refused(library, tmp_path):
    data = storage.to_dict(library)
    data["version"] = 99
    (tmp_path / "library.json").write_text(json.dumps(data))
    with pytest.raises(storage.StorageError, match="version"):
        storage.load(tmp_path / "library.json")


@pytest.mark.parametrize("text", ["not json", "[]", '{"version": 1, "books": []}',
                                  '{"version": 1, "books": [], "copies": [], "members": [], "loans": [{"out": "x"}]}'])
def test_a_damaged_file_is_refused_with_one_kind_of_error(text, tmp_path):
    (tmp_path / "library.json").write_text(text)
    with pytest.raises(storage.StorageError):
        storage.load(tmp_path / "library.json")


def test_no_file_yet_is_an_empty_library(tmp_path):
    assert storage.load_or_new(tmp_path / "nothing.json").members() == []
