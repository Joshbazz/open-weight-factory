"""Files that have had the readability pass stay readable.

The pass went file by file (design note, fifteenth slice) and covered every file of the package. From here on a
line over the limit, or a function longer than a screen, fails here. A new outbound adapter is held to it at once.
"""
import ast
import unittest

from tests.support import HARNESS

MAX_LINE = 120              # characters
MAX_FUNCTION = 45           # lines, docstring included: what fits on one screen
APPLICATION = ("round", "build", "check", "review", "judge", "retry", "examine", "plan_ticket", "prepare_pod", "evidence",
               "replay", "tracing", "job", "machine")
DOMAIN = ("records", "rules", "notes", "findings", "fit", "planning", "evidence", "summary", "measures", "prompts",
          "trace_facts", "renting", "reviewing")
DONE = ([f"application/{name}.py" for name in APPLICATION] + [f"domain/{name}.py" for name in DOMAIN]
        + ["ports.py", "settings.py", "bootstrap.py", "adapters/inbound/cli.py"]
        + sorted(f"adapters/outbound/{file.name}" for file in (HARNESS / "openfactory" / "adapters" / "outbound").glob("*.py")))


class TheFilesAlreadyDone(unittest.TestCase):
    def test_no_long_line_and_no_function_longer_than_a_screen(self):
        for name in DONE:
            source = (HARNESS / "openfactory" / name).read_text()
            with self.subTest(file=name):
                long_lines = [n for n, line in enumerate(source.splitlines(), 1) if len(line) > MAX_LINE]
                self.assertEqual(long_lines, [], f"lines over {MAX_LINE} characters")
                long_functions = [f"{node.name} ({node.end_lineno - node.lineno + 1} lines)" for node in ast.walk(ast.parse(source))
                                  if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.end_lineno - node.lineno + 1 > MAX_FUNCTION]
                self.assertEqual(long_functions, [], f"functions over {MAX_FUNCTION} lines")

    def test_every_file_named_is_there(self):
        for name in DONE:
            self.assertTrue((HARNESS / "openfactory" / name).is_file(), name)
