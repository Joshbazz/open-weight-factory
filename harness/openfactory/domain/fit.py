"""Two checks of the joined code that need no model and no test run: do the parts fit each other?

Parts are built apart, each against stand-ins for the others. A stand-in answers to whatever name its caller used,
so every part's tests can pass while the real parts do not fit. These checks read the joined tree the way Python's
import system would:

    interface   each function a part promised in the plan exists, with the promised parameters, and the other
                parts call it with arguments it accepts (S23)
    fit         each name a changed file reaches on another module of the repo is really defined there (S25:
                part c called `g.first_escalation_body`; part b had defined `first_contact_escalation_body`)

They report lines for the repair prompt. They start no repair by themselves.

Pure: the code is reached through a `Source` (read a file, ask whether one is there, find files by pattern), and
every path is relative to the root of the repo, with forward slashes.
"""
from __future__ import annotations

import ast
import difflib
import re
from pathlib import PurePosixPath
from dataclasses import dataclass
from typing import Optional, Protocol

from .records import Plan

# `module.func(params)` at the start of a line of a plan's "provides"
PROMISED = re.compile(r"^\s*`?([A-Za-z_][\w.]*)\.([A-Za-z_]\w*)\s*\(([^)]*)\)")
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
BLOCKS = (ast.If, ast.Try, ast.With, ast.For, ast.While)
MAX_NEAR_NAMES = 2


class Source(Protocol):
    """The joined code, as far as these checks need it."""

    def read(self, path: str) -> Optional[str]:
        """A file's text, or None when it is not there."""

    def is_file(self, path: str) -> bool: ...

    def find(self, pattern: str) -> list[str]:
        """Files matching a glob pattern ("apps/x/**/money.py")."""


# ==============================================================================================================
# The interface check: does each part provide what the plan promised the others?
# ==============================================================================================================


@dataclass(frozen=True)
class Promise:
    """One line of a plan's `provides` that reads as `module.function(parameters)`."""
    part: str
    module: str                     # "money", or dotted: "pkg.money"
    function: str
    parameters: tuple[str, ...]


@dataclass(frozen=True)
class Signature:
    """What a function, as written, will accept."""
    parameters: tuple[str, ...]
    any_keyword: bool               # it has **kwargs
    max_positional: Optional[int]   # None when it has *args


def promised_functions(plan: Plan) -> list[Promise]:
    found = []
    for part in plan.parts:
        for line in part.provides:
            match = PROMISED.match(line)
            if not match:
                continue
            # "amounts: list, *, rounding=2" -> amounts, rounding
            names = [x.strip().split("=")[0].split(":")[0].strip() for x in match.group(3).split(",")]
            parameters = tuple(name for name in names if name and name not in ("*", "/"))
            found.append(Promise(part.id, match.group(1), match.group(2), parameters))
    return found


def interface_misfits(source: Source, app: str, plan: Plan) -> list[str]:
    """It cannot see S22's misfit (a test stand-in left in sys.modules that shadowed the real module): the rule
    about stand-ins in a part's instructions is for that."""
    owner = {file: part.id for part in plan.parts for file in part.write_files}
    misfits = []
    for promise in promised_functions(plan):
        said = f"part {promise.part} promised {promise.module}.{promise.function}"
        file = file_of(promise, owner, source, app)
        if file is None:
            tail = promise.module.replace(".", "/") + ".py"
            misfits.append(f"{said}: no file {tail} in the joined change")
            continue
        try:
            module = ast.parse(source.read(file))
        except SyntaxError as error:
            misfits.append(f"{file} does not parse: {error}")
            continue
        definition = next((node for node in module.body
                           if isinstance(node, FUNCTIONS) and node.name == promise.function), None)
        if definition is None:
            misfits.append(f"{said}: {file} has no top-level {promise.function}")
            continue

        signature = signature_of(definition)
        missing = [name for name in promise.parameters if not accepts(signature, name)]
        if missing:
            misfits.append(f"{file}:{promise.function} lacks promised parameters {missing} "
                           f"(has {list(signature.parameters)})")
        misfits += calls_it_does_not_accept(source, owner, promise, signature, file)
    return misfits


def file_of(promise: Promise, owner: dict[str, str], source: Source, app: str) -> Optional[str]:
    """The file the promised module is in: the promising part's own file of that name, else one found under the
    app. None when there is none, or it cannot be read."""
    tail = promise.module.replace(".", "/") + ".py"
    owned = [file for file in owner if file.endswith("/" + tail) and owner[file] == promise.part]
    files = owned or [file for file in source.find(f"{app}/**/{tail.split('/')[-1]}") if file.endswith(tail)]
    if not files or source.read(files[0]) is None:
        return None
    return files[0]


def signature_of(definition) -> Signature:
    a = definition.args
    return Signature(parameters=tuple(x.arg for x in a.posonlyargs + a.args + a.kwonlyargs),
                     any_keyword=a.kwarg is not None,
                     max_positional=None if a.vararg else len(a.posonlyargs + a.args))


def accepts(signature: Signature, promised: str) -> bool:
    """A promised parameter is there by name; a promised `**name` is met by any `**kwargs`."""
    return promised in signature.parameters or (signature.any_keyword and promised.startswith("**"))


def calls_it_does_not_accept(source: Source, owner: dict[str, str], promise: Promise, signature: Signature,
                             defined_in: str) -> list[str]:
    """Every call to the promised function from another part's source files, checked against its signature."""
    function, leaf = promise.function, promise.module.split(".")[-1]
    misfits = []
    for file, its_part in owner.items():
        another_parts_source = its_part != promise.part and file.endswith(".py") and "/tests/" not in file
        if not another_parts_source or source.read(file) is None:
            continue
        try:
            caller = ast.parse(source.read(file))
        except SyntaxError:
            continue                                    # the fit check reports a file that does not parse

        # `from module import function` makes a bare `function(...)` a call to it.
        imported_bare = any(isinstance(x, ast.ImportFrom) and (x.module or "").split(".")[-1] == leaf
                            and any(name.name == function for name in x.names) for x in ast.walk(caller))
        for call in ast.walk(caller):
            if not isinstance(call, ast.Call):
                continue
            target = call.func
            through_module = (isinstance(target, ast.Attribute) and target.attr == function
                              and isinstance(target.value, ast.Name) and target.value.id == leaf)
            by_name = imported_bare and isinstance(target, ast.Name) and target.id == function
            if not (through_module or by_name):
                continue

            # A spread (`**opts`) has no name to check, and a function with **kwargs takes any name.
            unknown = [k.arg for k in call.keywords
                       if k.arg and k.arg not in signature.parameters and not signature.any_keyword]
            if unknown:
                misfits.append(f"{file}:{call.lineno} calls {function} with {unknown}, "
                               f"which {defined_in}:{function} does not accept")
            if signature.max_positional is not None and len(call.args) > signature.max_positional:
                misfits.append(f"{file}:{call.lineno} passes {len(call.args)} positional arguments "
                               f"to {function}, which takes {signature.max_positional}")
    return misfits


# ==============================================================================================================
# The fit check: is every name one module uses on another really defined there?
# ==============================================================================================================


def fit_misfits(source: Source, changed) -> list[str]:
    """For every source file the change touches (tests left out): each `alias.name` on a module of this repo, and
    each `from .module import name`, must be defined at the top of that module's file as it stands in the tree.
    A module with a module-level `__getattr__` or a star import is skipped: anything may exist there."""
    code = JoinedCode(source)
    misfits = []
    for file in changed:
        if not file.endswith(".py") or "/tests/" in file or not source.is_file(file):
            continue
        try:
            module = ast.parse(source.read(file))
        except SyntaxError as error:
            misfits.append(f"{file}: does not parse ({error.msg}, line {error.lineno})")
            continue
        alias, bad_imports = modules_it_names(code, file, module)
        misfits += bad_imports
        misfits += names_used_that_are_not_there(code, file, module, alias)
    return misfits


class JoinedCode:
    """The tree, with the two questions the fit check asks of it. The names at the top of a module are worked out
    once per file."""

    def __init__(self, source: Source):
        self.source, self._names = source, {}

    def names_at_the_top_of(self, file: str) -> Optional[set]:
        """Every name bound at module level, through if / try / with / for / while blocks. None when the module
        is open-ended (a star import, a module-level `__getattr__`) or does not parse: anything may exist there."""
        if file not in self._names:
            self._names[file] = self._read_names(file)
        return self._names[file]

    def _read_names(self, file: str) -> Optional[set]:
        try:
            module = ast.parse(self.source.read(file) or "")
        except SyntaxError:
            return None
        names, open_ended = set(), False
        waiting = list(module.body)
        while waiting:
            node = waiting.pop()
            if isinstance(node, FUNCTIONS + (ast.ClassDef,)):
                names.add(node.name)
                open_ended |= node.name == "__getattr__"
            elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                for target in (node.targets if isinstance(node, ast.Assign) else [node.target]):
                    names |= names_in(target)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for imported in node.names:
                    open_ended |= imported.name == "*"
                    names.add((imported.asname or imported.name).split(".")[0])
            elif isinstance(node, BLOCKS):
                # `for name in ...:` and `with ... as name:` bind too, and so does anything inside the block.
                if isinstance(node, ast.For):
                    names |= names_in(node.target)
                for item in getattr(node, "items", []):
                    if item.optional_vars:
                        names |= names_in(item.optional_vars)
                for block in ("body", "orelse", "finalbody", "handlers"):
                    for inner in getattr(node, block, []) or []:
                        waiting += inner.body if isinstance(inner, ast.ExceptHandler) else [inner]
        return None if open_ended else names

    def file_of_module(self, importing_file: str, module: str, level: int) -> Optional[str]:
        """The .py file (or package __init__) a module path names, or None when it is not a file of this repo.
        A relative import (`level` dots) starts from the importing file's folder; an absolute one from the first
        folder above it that is not a package."""
        here = PurePosixPath(importing_file).parent
        if level:
            base = here
            for _ in range(level - 1):
                base = base.parent
        else:
            is_a_package = lambda folder: self.source.is_file(str(folder / "__init__.py"))
            not_packages = (folder for folder in [here, *here.parents] if not is_a_package(folder))
            base = next(not_packages, PurePosixPath("."))
        path = base.joinpath(*module.split(".")) if module else base
        if path.name and self.source.is_file(str(path.with_suffix(".py"))):
            return str(path.with_suffix(".py"))
        if self.source.is_file(str(path / "__init__.py")):
            return str(path / "__init__.py")
        return None


def names_in(target) -> set:
    return {node.id for node in ast.walk(target) if isinstance(node, ast.Name)}


def modules_it_names(code: JoinedCode, file: str, module) -> tuple[dict[str, str], list[str]]:
    """-> (local name -> the module file it stands for, and a misfit for each `from module import name` whose
    name that module does not define).

    Three ways a file gives a module a local name: `from pkg import module`, `import pkg.module as m`, and
    `m = importlib.import_module("pkg.module")`."""
    alias, misfits = {}, []
    for node in ast.walk(module):
        if isinstance(node, ast.ImportFrom):
            from_file = code.file_of_module(file, node.module or "", node.level)
            for imported in node.names:
                if imported.name == "*":
                    continue
                dotted = ((node.module + ".") if node.module else "") + imported.name
                as_a_module = code.file_of_module(file, dotted, node.level)
                if as_a_module is not None:                         # `from pkg import module`
                    alias[imported.asname or imported.name] = as_a_module
                elif from_file is not None and not from_file.endswith("__init__.py"):
                    # `from module import name`
                    have = code.names_at_the_top_of(from_file)
                    if have is not None and imported.name not in have:
                        misfits.append(f"{file}:{node.lineno}: imports `{imported.name}` from {from_file}, "
                                       f"which defines no such name" + near(imported.name, have))
        elif isinstance(node, ast.Import):
            for imported in node.names:
                found = code.file_of_module(file, imported.name, 0)
                if found is not None and imported.asname:
                    alias[imported.asname] = found
        elif is_a_load_by_name(node):
            found = file_loaded_by_name(code, file, node.value.args[0].value)
            if found is not None:
                alias[node.targets[0].id] = found
    return alias, misfits


def is_a_load_by_name(node) -> bool:
    """`name = importlib.import_module("pkg.mod")` or `name = import_module("pkg.mod")`: one name, one
    string."""
    if not (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)):
        return False
    call = node.value
    if not isinstance(call, ast.Call):
        return False
    called = getattr(call.func, "attr", getattr(call.func, "id", ""))
    one_string = bool(call.args) and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str)
    return called == "import_module" and one_string


def file_loaded_by_name(code: JoinedCode, file: str, dotted: str) -> Optional[str]:
    """The file `import_module(dotted)` would load. An absolute path that cannot be followed from here is looked
    for by its last two names anywhere in the repo, and taken only when exactly one file has them."""
    level = len(dotted) - len(dotted.lstrip("."))
    found = code.file_of_module(file, dotted.lstrip("."), level)
    if found is None and not level:
        hits = code.source.find("**/" + "/".join(dotted.split(".")[-2:]) + ".py")
        found = hits[0] if len(hits) == 1 else None
    return found


def names_used_that_are_not_there(code: JoinedCode, file: str, module, alias: dict[str, str]) -> list[str]:
    """Each `alias.name` where the module behind `alias` defines no `name`. Reported once per name."""
    own_value_at = where_a_name_is_its_own_value(module)
    misfits, seen = [], set()
    for node in ast.walk(module):
        if not (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)):
            continue
        local, name = node.value.id, node.attr
        if local not in alias or local in own_value_at.get(id(node), ()):
            continue
        have = code.names_at_the_top_of(alias[local])
        if have is None or name in have or name.startswith("__") or (local, name) in seen:
            continue
        seen.add((local, name))
        misfits.append(f"{file}:{node.lineno}: uses `{local}.{name}`, but {alias[local]} defines no `{name}`"
                       + near(name, have))
    return misfits


def where_a_name_is_its_own_value(module) -> dict[int, set]:
    """Attribute node -> the names the function around it binds itself.

    A function that binds the alias's name (a parameter, a loop variable, `esc = module.run(...)`) means its own
    value there, not the module. S25's one false flag was `esc.get` on a local dict named like a module."""
    bound_at: dict[int, set] = {}
    for function in ast.walk(module):
        if not isinstance(function, FUNCTIONS + (ast.Lambda,)):
            continue
        bound = {arg.arg for arg in ast.walk(function.args) if isinstance(arg, ast.arg)}
        bound |= {x.id for x in ast.walk(function)
                  if isinstance(x, ast.Name) and isinstance(x.ctx, (ast.Store, ast.Del))}
        for inner in ast.walk(function):
            if isinstance(inner, ast.Attribute):
                bound_at.setdefault(id(inner), set()).update(bound)
    return bound_at


def near(name: str, have: set) -> str:
    """" (it has: `a`, `b`)": up to two names the module does define that look like the one asked for."""
    close = difflib.get_close_matches(name, sorted(have), n=MAX_NEAR_NAMES, cutoff=0.6)
    return f" (it has: {', '.join('`' + x + '`' for x in close)})" if close else ""
