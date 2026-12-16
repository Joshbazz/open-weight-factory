"""Pytest plugin loaded on the pod for every Qwen role (PYTEST_PLUGINS=lab_narrow, set by agent-dsh.sh).

The gate runs the whole suite on the laptop after the session ends. A session that runs it again on the pod spends
minutes of its clock on a result it will get anyway: S20's reviewer spent ~4.5 min, S21's repair ran `pytest tests`
three times (945 s of tool time). A prompt line did not stop either, so this refuses any run that selects more than
LAB_MAX_TESTS tests (default 300; the largest test file the lab had met has 172). It counts after -k and
deselection, so it holds for `run-tests ... -- tests`, `python -m pytest tests -q` and any other spelling.
"""
import os

import pytest


def _refuse(config, n):
    cap = int(os.environ.get("LAB_MAX_TESTS", "300") or 0)
    if cap and n > cap:
        msg = (f"lab: refused: this run selects {n} tests and the cap in this session is {cap}. The gate runs the "
               f"whole suite after you finish, so do not run it here. Run one file (tests/test_x.py), one test "
               f"(tests/test_x.py::test_y) or a narrow -k.")
        config.get_terminal_writer().line(msg, red=True)
        pytest.exit(msg, returncode=4)


def pytest_collection_finish(session):
    if hasattr(session.config, "workerinput"):    # an xdist worker: the controller below decides, once
        return
    _refuse(session.config, len(session.items))


@pytest.hookimpl(optionalhook=True)
def pytest_xdist_node_collection_finished(node, ids):
    """With -n N the controller collects nothing itself; each worker reports its ids here (S21's repair used -n 2)."""
    _refuse(node.config, len(ids))
