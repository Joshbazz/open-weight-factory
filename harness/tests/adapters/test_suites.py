"""The suite runner, with the pod and docker replaced by recorders: the exact commands it sends."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from openfactory.adapters.outbound.suites import Suites
from tests.support import FakePod, TICKETS


