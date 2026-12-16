"""Do the parts of a change fit each other: the interface check and the fit check."""
import re
import tempfile
import unittest
from pathlib import Path

from openfactory.adapters.outbound.source_folder import SourceFolder
from openfactory.domain.fit import fit_misfits, interface_misfits
from openfactory.domain.records import Plan, PlanPart


class DoThePartsFit(unittest.TestCase):
    """The interface check and the fit check."""

    PLAN = Plan((PlanPart("a", "money", ("app/pkg/money.py",), provides=("money.total(amounts, rounding=2)", "money.refund(order)")),
                 PlanPart("b", "orders", ("app/pkg/orders.py",))))
    FILES = {"app/pkg/__init__.py": "",
             "app/pkg/money.py": "RATE = 2\n\ndef total(amounts):\n    return sum(amounts)\n\ndef first_contact_body(order):\n    return ''\n",
             "app/pkg/orders.py": ("from . import money\nfrom .money import refnd\n\ndef run(order):\n    money.total([1], 2, 3)\n"
                                   "    money.total([1], places=2)\n    return money.first_body(order), money.RATE, money.__name__\n\n"
                                   "def local(money):\n    return money.anything\n")}

    def tree(self, tmp):
        for name, text in self.FILES.items():
            (Path(tmp) / name).parent.mkdir(parents=True, exist_ok=True)
            (Path(tmp) / name).write_text(text)
        return Path(tmp)

    def test_a_promised_function_that_is_missing_short_or_miscalled_is_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            found = interface_misfits(SourceFolder(self.tree(tmp)), "app", self.PLAN)
        self.assertEqual(found, [
            "app/pkg/money.py:total lacks promised parameters ['rounding'] (has ['amounts'])",
            "app/pkg/orders.py:5 passes 3 positional arguments to total, which takes 1",
            "app/pkg/orders.py:6 calls total with ['places'], which app/pkg/money.py:total does not accept",
            "part a promised money.refund: app/pkg/money.py has no top-level refund"])

    def test_a_name_another_module_does_not_define_is_named_with_the_nearest_it_has(self):
        with tempfile.TemporaryDirectory() as tmp:
            found = fit_misfits(SourceFolder(self.tree(tmp)), ("app/pkg/orders.py", "app/pkg/money.py"))
        self.assertEqual(found, [
            "app/pkg/orders.py:2: imports `refnd` from app/pkg/money.py, which defines no such name",
            "app/pkg/orders.py:7: uses `money.first_body`, but app/pkg/money.py defines no `first_body` (it has: `first_contact_body`)"])


class Tree:
    """The joined code as a dict of path -> text: all the fit checks ask of it."""

    def __init__(self, files: dict):
        self.files, self.searched = dict(files), []

    def read(self, path):
        return self.files.get(path)

    def is_file(self, path):
        return path in self.files

    def find(self, pattern):
        self.searched.append(pattern)
        as_regex = re.escape(pattern).replace(r"\*\*/", "(?:.*/)?").replace(r"\*", "[^/]*")
        return sorted(f for f in self.files if re.fullmatch(as_regex, f))


def plan_of(provides, a_files=("app/pkg/money.py",), b_files=("app/pkg/orders.py",)):
    return Plan((PlanPart("a", "money", tuple(a_files), provides=tuple(provides)), PlanPart("b", "orders", tuple(b_files))))


class ThePromisedInterface(unittest.TestCase):
    """interface_misfits(), case by case, on code held in memory."""

    MONEY = "def total(amounts, *, rounding=2):\n    return sum(amounts)\n"

    def misfits(self, provides, orders="", money=None, **more):
        files = {"app/pkg/money.py": self.MONEY if money is None else money, "app/pkg/orders.py": orders, **more}
        return interface_misfits(Tree(files), "app", plan_of(provides))

    def test_a_promise_kept_is_no_misfit_whatever_marks_its_signature_carries(self):
        for promise in ("money.total(amounts, *, rounding=2)", "money.total(amounts: list, rounding: int = 2)", "money.total(amounts)"):
            self.assertEqual(self.misfits([promise], "from . import money\nmoney.total([1], rounding=3)\n"), [], promise)
        self.assertEqual(self.misfits(["money.noargs()"], money="def noargs():\n    return 1\n"), [])
        self.assertEqual(self.misfits(["a line that promises no function"]), [])

    def test_a_catch_all_excuses_only_a_promised_catch_all(self):
        with_kw = "def total(amounts, **opts):\n    return sum(amounts)\n"
        self.assertEqual(self.misfits(["money.total(amounts, **opts)"], money=with_kw), [])
        self.assertEqual(self.misfits(["money.total(amounts, rounding)"], money=with_kw),
                         ["app/pkg/money.py:total lacks promised parameters ['rounding'] (has ['amounts'])"])

    def test_the_owning_parts_file_is_the_one_read_when_two_files_share_a_name(self):
        plan = Plan((PlanPart("a", "money", ("app/pkg/money.py",), provides=("money.total(amounts)",)), PlanPart("b", "other", ("app/other/money.py",))))
        tree = Tree({"app/pkg/money.py": self.MONEY, "app/other/money.py": "RATE = 2\n"})
        self.assertEqual(interface_misfits(tree, "app", plan), [])
        self.assertEqual(tree.searched, [], "the plan says whose file it is; the tree is not searched")

    def test_a_module_no_part_owns_is_looked_for_in_the_app(self):
        plan = Plan((PlanPart("a", "orders", ("app/pkg/orders.py",), provides=("pkg.money.total(amounts)", "pkg.money.refund(order)")),))
        tree = Tree({"app/pkg/money.py": self.MONEY, "app/elsewhere/money.py": "x = 1\n", "app/pkg/orders.py": ""})
        self.assertEqual(interface_misfits(tree, "app", plan), ["part a promised pkg.money.refund: app/pkg/money.py has no top-level refund"])
        self.assertEqual(tree.searched, ["app/**/money.py"] * 2)

    def test_a_promised_module_that_is_nowhere_or_does_not_parse_is_named(self):
        plan = Plan((PlanPart("a", "x", ("app/pkg/orders.py",), provides=("gone.total(amounts)",)),))
        self.assertEqual(interface_misfits(Tree({"app/pkg/orders.py": ""}), "app", plan), ["part a promised gone.total: no file gone.py in the joined change"])
        self.assertEqual(self.misfits(["money.total(amounts)"], money="def total(:\n")[0][:36], "app/pkg/money.py does not parse: inv")

    def test_only_another_parts_source_files_are_read_for_calls(self):
        bad_call = "from . import money\nmoney.total([1], places=2)\n"
        plan = Plan((PlanPart("a", "money", ("app/pkg/money.py", "app/pkg/helper.py"), provides=("money.total(amounts)",)),
                     PlanPart("b", "orders", ("app/pkg/tests/test_orders.py", "app/pkg/notes.md", "app/pkg/never_written.py"))))
        tree = Tree({"app/pkg/money.py": self.MONEY, "app/pkg/helper.py": bad_call, "app/pkg/tests/test_orders.py": bad_call, "app/pkg/notes.md": bad_call})
        self.assertEqual(interface_misfits(tree, "app", plan), [], "the owner's own file, a test file, a file that is not python, a file never written")
        self.assertEqual(self.misfits(["money.total(amounts)"], "def broken(:\n"), [], "a caller that does not parse is the fit check's to report")

    def test_a_call_through_a_bare_import_is_checked_and_a_namesake_is_not(self):
        self.assertEqual(self.misfits(["money.total(amounts)"], "from .money import total\ntotal([1], places=2)\ntotal([1], 2, 3)\n"),
                         ["app/pkg/orders.py:2 calls total with ['places'], which app/pkg/money.py:total does not accept",
                          "app/pkg/orders.py:3 passes 3 positional arguments to total, which takes 1"])
        self.assertEqual(self.misfits(["money.total(amounts)"], "from .other import total\ntotal([1], places=2)\n"), [], "total from another module")
        self.assertEqual(self.misfits(["money.total(amounts)"], "from .money import RATE\n\ndef total(x, places):\n    pass\n\ntotal([1], places=2)\n"), [],
                         "its own total: the import brought in something else")
        self.assertEqual(self.misfits(["money.total(amounts)"], "from .money import total\nprint([1], places=2)\n"), [], "another function called beside it")
        self.assertEqual(self.misfits(["money.total(amounts)"], "from . import other\nother.total([1], places=2)\n"), [], "total on another module")

    def test_what_a_call_may_pass(self):
        self.assertEqual(self.misfits(["money.total(amounts)"], "from . import money\nmoney.total([1], **opts)\nmoney.total(*many)\n"), [],
                         "a spread of keywords cannot be read, and is not guessed at")
        any_kw = "def total(amounts, *more, **opts):\n    return 0\n"
        self.assertEqual(self.misfits(["money.total(amounts)"], "from . import money\nmoney.total([1], 2, 3, places=2)\n", money=any_kw), [])


class NamesUsedAcrossModules(unittest.TestCase):
    """fit_misfits(), case by case, on code held in memory."""

    def misfits(self, user, money="RATE = 2\n", path="app/pkg/orders.py", **more):
        files = {"app/pkg/__init__.py": "", "app/pkg/money.py": money, path: user, **more}
        return fit_misfits(Tree(files), (path,))

    def test_a_name_bound_anywhere_at_the_top_of_the_module_counts(self):
        money = ("import os\nfrom json import loads as read\ntry:\n    FAST = 1\nexcept ImportError:\n    SLOW = 2\nelse:\n    OK = 3\nfinally:\n    DONE = 4\n"
                 "if os.name:\n    A = 1\nelse:\n    B = 2\nfor I in range(2):\n    pass\nwith open(__file__) as F:\n    G = 1\nX, (Y, Z) = 1, (2, 3)\nN: int = 1\nN += 1\n"
                 "class K:\n    inner = 1\n\nasync def go():\n    hidden = 1\n")
        used = "from . import money\n" + "\n".join(f"money.{n}" for n in ("os", "read", "FAST", "SLOW", "OK", "DONE", "A", "B", "I", "F", "G", "X", "Y", "Z", "N", "K", "go"))
        self.assertEqual(self.misfits(used, money), [])
        self.assertEqual(self.misfits("from . import money\nmoney.inner\nmoney.hidden\nmoney.loads\n", money),
                         ["app/pkg/orders.py:2: uses `money.inner`, but app/pkg/money.py defines no `inner`",
                          "app/pkg/orders.py:3: uses `money.hidden`, but app/pkg/money.py defines no `hidden`",
                          "app/pkg/orders.py:4: uses `money.loads`, but app/pkg/money.py defines no `loads`"])

    def test_a_module_that_may_hold_anything_is_not_checked(self):
        for open_ended in ("from .rates import *\n", "def __getattr__(name):\n    return 1\n", "def broken(:\n"):
            self.assertEqual(self.misfits("from . import money\nfrom .money import anything\nmoney.whatever\n", open_ended), [], open_ended)

    def test_a_name_used_twice_is_reported_once_and_a_dunder_never(self):
        self.assertEqual(len(self.misfits("from . import money\nmoney.gone\nmoney.gone\nmoney.__name__\nmoney.__doc__\n")), 1)

    def test_a_relative_import_from_two_folders_up(self):
        found = self.misfits("from ..money import gone\nfrom .. import money\nmoney.also_gone\n", path="app/pkg/sub/user.py", **{"app/pkg/sub/__init__.py": ""})
        self.assertEqual(found, ["app/pkg/sub/user.py:1: imports `gone` from app/pkg/money.py, which defines no such name",
                                 "app/pkg/sub/user.py:3: uses `money.also_gone`, but app/pkg/money.py defines no `also_gone`"])

    def test_an_absolute_import_starts_at_the_first_folder_above_that_is_not_a_package(self):
        found = self.misfits("from pkg.money import gone\nimport pkg.money as m\nimport pkg.money\nm.also_gone\n")
        self.assertEqual(found, ["app/pkg/orders.py:1: imports `gone` from app/pkg/money.py, which defines no such name",
                                 "app/pkg/orders.py:4: uses `m.also_gone`, but app/pkg/money.py defines no `also_gone`"])

    def test_a_module_outside_the_repo_and_a_package_are_left_alone(self):
        self.assertEqual(self.misfits("import os\nimport json as j\nfrom os import nothing\nfrom . import gone\nfrom .rates import *\nos.nope\nj.nope\n"), [])

    def test_a_module_loaded_by_name_is_followed(self):
        load = lambda call: f"import importlib\nm = {call}\nm.gone\n"
        flagged = ["app/pkg/orders.py:3: uses `m.gone`, but app/pkg/money.py defines no `gone`"]
        self.assertEqual(self.misfits(load('importlib.import_module("pkg.money")')), flagged)
        self.assertEqual(self.misfits(load('importlib.import_module("pkg.money")'), **{"lib/pkg/money.py": "gone = 1\n"}), flagged,
                         "a name that resolves from here is not searched for elsewhere")
        self.assertEqual(self.misfits(load('import_module(".money", __package__)')), flagged)
        self.assertEqual(self.misfits(load('importlib.import_module("far.pkg.money")')), flagged, "found by its last two names, when only one file has them")
        self.assertEqual(self.misfits(load('importlib.import_module("far.pkg.money")'), **{"lib/pkg/money.py": "gone = 1\n"}), [], "two files have them: not guessed")
        self.assertEqual(self.misfits(load('importlib.import_module(".rates", __package__)'), **{"lib/pkg/rates.py": "x = 1\n"}), [],
                         "a relative name that is not there is not searched for elsewhere")
        for not_a_load in ('load_plugin("pkg.money")', "importlib.import_module(name)", "importlib.import_module()", 'importlib.import_module("os")'):
            self.assertEqual(self.misfits(load(not_a_load)), [], not_a_load)
        self.assertEqual(self.misfits('import importlib\nm = n = importlib.import_module("pkg.money")\nm.gone\n'), [], "two names at once: not followed")
        only_last_two = Tree({"app/pkg/orders.py": load('importlib.import_module("a.b.c.money")'), "x/c/money.py": "y = 1\n"})
        self.assertEqual(fit_misfits(only_last_two, ("app/pkg/orders.py",)), ["app/pkg/orders.py:3: uses `m.gone`, but x/c/money.py defines no `gone`"])
        self.assertEqual(only_last_two.searched, ["**/c/money.py"])

    def test_a_local_of_the_same_name_is_its_own_value_there(self):
        user = ("from . import money\n\ndef a(money):\n    return money.anything\n\ndef b():\n    money = {}\n    return money.get\n\n"
                "def c():\n    for money in []:\n        money.x\n\nd = lambda money: money.y\n\ndef e():\n    return money.gone\n")
        self.assertEqual(self.misfits(user), ["app/pkg/orders.py:17: uses `money.gone`, but app/pkg/money.py defines no `gone`"])

    def test_what_is_not_read(self):
        tree = Tree({"app/pkg/__init__.py": "", "app/pkg/money.py": "RATE = 2\n", "app/pkg/tests/test_a.py": "from .. import money\nmoney.gone\n",
                        "app/pkg/notes.md": "from . import money\nmoney.gone\n", "app/pkg/broken.py": "def x(:\n"})
        self.assertEqual(fit_misfits(tree, ("app/pkg/tests/test_a.py", "app/pkg/notes.md", "app/pkg/deleted.py", "app/pkg/broken.py")),
                         ["app/pkg/broken.py: does not parse (invalid syntax, line 1)"])

    def test_at_most_two_near_names_are_offered(self):
        found = self.misfits("from . import money\nmoney.first_body\n", "first_body_a = 1\nfirst_body_b = 2\nfirst_body_c = 3\nunrelated = 4\n")
        self.assertEqual(found[0].count("`first_body_"), 2)
        self.assertNotIn("it has", self.misfits("from . import money\nmoney.zzz\n", "unrelated = 4\n")[0])
