"""The command line's contract: for each command, the exit code, the one JSON object on stdout, and that its keys
are the ones `capabilities` promises. People and agents both read this output, so a change to it is a breaking change.

Each test calls main() the way `python3 -m openfactory ...` does. The places a command reads and writes are
swapped for a scratch folder, and anything that would reach a pod, docker or Claude is swapped for a replay of a
saved round; the command's own code runs unchanged.
"""
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from openfactory import bootstrap
from openfactory.adapters.inbound import cli
from openfactory.adapters.outbound.evidence_folder import EvidenceFolder
from openfactory.adapters.outbound.pod_ssh import PodError
from openfactory.adapters.outbound.replay import ReplayBuilder, ReplayChecker, ReplayJudge
from openfactory.adapters.outbound.run_folder import RunFolder
from openfactory.application.job import Ports
from openfactory.domain.records import Kit, PlanDraft
from tests.application.made_up import Rental
from dataclasses import replace

from openfactory.adapters.outbound.git_history import GitHistory
from openfactory.adapters.outbound.git_workspace import GitWorkspace
from openfactory.adapters.outbound.tickets_folder import TicketsFolder
from tests.support import HARNESS, P, RUNS, FakePod, FixtureWorkspace, at_fixture, fixture_repo, workspace

VERSION = "qwen3.8-27b.v1"
Places = bootstrap.Places               # the real one, kept before any test swaps it
Provider = bootstrap.provider


