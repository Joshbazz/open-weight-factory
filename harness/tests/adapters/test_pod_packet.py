"""The packet a session is sent: the trace is handed over in it."""
import json
import tempfile
import unittest
from pathlib import Path

from openfactory.adapters.outbound.pod_packet import PacketWriter
from openfactory.adapters.outbound.span_file import SpanFile
from openfactory.application.build import BUILD_LIMITS
from openfactory.domain.records import SessionRequest
from tests.support import TICKETS




