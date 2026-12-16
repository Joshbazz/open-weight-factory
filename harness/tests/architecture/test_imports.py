"""The rule the whole shape rests on, checked by reading the imports."""
import re
import unittest

from tests.support import HARNESS


class TheCoreKnowsNothingOutsideItself(unittest.TestCase):
    """The rule the whole shape rests on, checked by reading the imports: the domain and the application reach
    the world only through ports. An adapter, the wiring, a file or a subprocess named in the core fails here."""

    PACKAGE = HARNESS / "openfactory"
    OUTSIDE = re.compile(r"^\s*(?:from|import)\s+(\S*adapters\S*|\S*bootstrap\S*|subprocess|os|shutil|tempfile|socket|time)\b", re.M)

    # PurePosixPath is arithmetic on names; Path and open() reach the disk
    A_REAL_PATH = re.compile(r"pathlib import (?!PurePosixPath$)|^import pathlib|[^.\w]open\(", re.M)

    def test_the_domain_and_the_application_import_no_adapter_and_touch_no_file(self):
        for ring in ("domain", "application"):
            for source in sorted((self.PACKAGE / ring).glob("*.py")):
                with self.subTest(file=f"{ring}/{source.name}"):
                    self.assertEqual(self.OUTSIDE.findall(source.read_text()), [])
                    self.assertEqual(self.A_REAL_PATH.findall(source.read_text()), [])

    def test_the_domain_does_not_import_the_application(self):
        for source in sorted((self.PACKAGE / "domain").glob("*.py")):
            self.assertNotRegex(source.read_text(), r"from \.\.(application|ports)")

    def test_the_way_in_does_not_decide(self):
        """The command line may call a use case and print; it may not reach a stage or a rule directly."""
        cli = (self.PACKAGE / "adapters" / "inbound" / "cli.py").read_text()
        self.assertNotRegex(cli, r"application\.(build|check|review|judge|retry)\b|domain\.rules")

    def test_the_core_names_no_inference_engine_no_provider_and_no_agent_program(self):
        """An import is not the only way to depend on a vendor: a file name in a command string does it too.
        (Until 2026-11-26 preparing a pod named vLLM's files; the import rule could not see that.)"""
        vendors = re.compile(r"vllm|sglang|llama|runpod|\bdsh\b|deepseek", re.I)
        for ring in ("domain", "application"):
            for source in sorted((self.PACKAGE / ring).glob("*.py")):
                with self.subTest(file=f"{ring}/{source.name}"):
                    named = [line.strip() for line in source.read_text().splitlines() if vendors.search(line)]
                    self.assertEqual(named, [])

