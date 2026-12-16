"""One round replayed with tracing on: everything that happened is in one trace."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from openfactory import bootstrap
from openfactory.adapters.outbound.evidence_folder import EvidenceFolder
from openfactory.adapters.outbound.replay import ReplayBuilder, ReplayChecker, ReplayJudge
from openfactory.adapters.outbound.run_folder import RunFolder
from openfactory.adapters.outbound.span_file import SpanFile, read_spans
from openfactory.adapters.outbound.telemetry import join_trace, write_spans
from openfactory.application.evidence import session_status
from openfactory.application.job import Ports
from openfactory.application.round import run_round
from openfactory.domain.measures import measures
from openfactory.settings import RoundSettings
from tests.support import P, RUNS, TICKETS, workspace




