"""The examine use case on saved controls and saved reviewer cases."""
import json
import tempfile
import unittest
from pathlib import Path

from openfactory.adapters.outbound.replay import ReplayBuilder, ReplayChecker, ReplayJudge
from openfactory.adapters.outbound.run_folder import RunFolder, review_json
from openfactory.application.examine import examine_change
from openfactory.application.job import Ports
from tests.support import CONTROLS, REVIEWER_CASES, P, TICKETS, as_saved, workspace


