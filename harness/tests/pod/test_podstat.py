"""pod/podstat.py: the per-session figures counted on the pod, here run over the saved sessions of one round.

The script was made to take the engine's log and the agent program's event log by name (2026-11-27). For dsh on
vLLM, the only pair that has run, it must count exactly what it counted before: `as_it_was` is the script from the
commit before that change, run on the same sessions.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.support import HARNESS, RUNS

SCRIPT = HARNESS / "pod" / "podstat.py"
BEFORE = "96fa360"                      # the last commit in which the script named dsh and vLLM itself
VLLM_LOG = ("INFO 11-24 loggers.py: Engine 000: Avg prompt throughput: 812.5 tokens/s, Avg generation throughput: 96.4 tokens/s, "
            "Running: 3 reqs, Waiting: 1 reqs, GPU KV cache usage: 12.5%, Prefix cache hit rate: 81.0%\n")



if __name__ == "__main__":
    unittest.main()
