"""The saved planner runs give the saved plans."""
import json
import tempfile
import unittest
from pathlib import Path

from openfactory.adapters.outbound.planner_claude import ClaudePlanner
from openfactory.application.check import check
from openfactory.application.plan_ticket import plan_ticket
from tests.support import RECORDS, TICKETS, workspace


PLANNED = [RECORDS / "S29-prep" / f"planner-{t}" for t in ("T-1216", "T-1319", "T-1346")] + [RECORDS / "S35-prep" / "planner-T-1322"]


