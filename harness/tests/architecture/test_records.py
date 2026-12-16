"""Every record in the core is frozen: once a stage has returned one, no later stage can change what it said."""
import dataclasses
import importlib
import inspect
import unittest

from tests.support import HARNESS


class RecordsCannotBeChanged(unittest.TestCase):
    def test_every_dataclass_in_the_domain_and_the_application_is_frozen(self):
        seen = 0
        for ring in ("domain", "application"):
            for source in sorted((HARNESS / "openfactory" / ring).glob("*.py")):
                module = importlib.import_module(f"openfactory.{ring}.{source.stem}")
                for name, cls in inspect.getmembers(module, inspect.isclass):
                    if dataclasses.is_dataclass(cls) and cls.__module__ == module.__name__:
                        seen += 1
                        with self.subTest(record=f"{ring}/{source.name}:{name}"):
                            self.assertTrue(cls.__dataclass_params__.frozen)
        self.assertGreater(seen, 30)
