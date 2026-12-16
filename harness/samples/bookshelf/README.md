# bookshelf

A small repo to build tickets in. It holds one app, `apps/library`: the records of a lending library.

    apps/library/library/catalog.py    the books a library owns and each copy of them
    apps/library/library/loans.py      members, lending a copy, taking it back, renewing, fines
    apps/library/library/storage.py    a library saved to one JSON file and read back
    apps/library/tests/                its tests

Standard library only. To run the tests:

    cd apps/library && python -m pytest tests -q
