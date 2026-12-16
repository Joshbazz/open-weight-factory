"""The pod builder: picking up a round that was interrupted."""
import json
import tempfile
import unittest
from pathlib import Path

from openfactory.adapters.outbound.pod_packet import PacketWriter
from openfactory.adapters.outbound.pod_ssh import PodBuilder
from openfactory.application.build import BUILD_LIMITS
from openfactory.domain.records import SessionRequest
from tests.support import FakePod, TICKETS


