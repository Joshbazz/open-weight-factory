"""The kit sent to a pod."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from openfactory.adapters.outbound.pod_kit import KitBuilder
from tests.support import at_fixture, TICKETS, repo_path


