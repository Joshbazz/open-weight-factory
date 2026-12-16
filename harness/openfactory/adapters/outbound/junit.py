"""Reading a junit report: which tests a suite run had, and which of them passed."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from ...domain.records import TestList


def test_list(report: str) -> TestList:
    """Tests are named "<classname>::<name>", as junit names them. A report that is not there gives an empty list."""
    path = Path(report) if report else None
    if not path or not path.exists():
        return TestList()
    present, passed = set(), set()
    for case in ET.parse(path).getroot().iter("testcase"):
        name = f"{case.get('classname')}::{case.get('name')}"
        present.add(name)
        if not any(child.tag in ("failure", "error", "skipped") for child in case):
            passed.add(name)
    return TestList(frozenset(present), frozenset(passed))
