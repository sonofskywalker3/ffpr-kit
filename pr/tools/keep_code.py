"""What of its source files a computation stands on (keep.py): the functions it ran and what they can see, not the whole
file. Nearly every change to the tools touches prdata.py, port.py or another file everything reads; most of them change
nothing a given computation ran.

    parts(source)                  a source file as its definitions and statements, each with a digest
    reach({file: (parts, ran)})    -> Seen: every name the functions that ran, and what those need, mention
    digest(parts, ran, seen)       what the file gives a computation that ran `ran` and mentions `seen`

Two versions of a file with one digest() give the computation the same thing. What is in it:
  - a function that ran: all of it
  - a function that didn't: how it is declared, when something mentions its name. (Its body can change: the functions that
    ran are the same and read the same, so they go the same way again and still don't run it.) Nothing when nothing does:
    it may come, go or change
  - a module's or class's own statements: all of them, they run at import; but a plain assignment nothing mentions, an
    unused import of Python's own and the `if __name__ == "__main__"` block are left out, and comments, layout and
    docstrings (unless something mentions __doc__)
A name counts as mentioned wherever it stands, as a name, an attribute or a text, in any of the files: too often rather than
too rarely. Code that finds names by working them out (globals(), getattr(x, "port_" + kind)) mentions them all: then
only the bodies of functions that didn't run are left out.
"""
import ast
import builtins
import hashlib
import sys

VERSION = 1

# decorators that do nothing but wrap the function, and calls that make a value and nothing else
PLAIN_DECORATORS = {"lru_cache", "cache", "wraps", "staticmethod", "classmethod", "property", "contextmanager", "dataclass"}
QUIET_CALLS = {"dict", "list", "set", "tuple", "frozenset", "range", "sorted", "len", "int", "str", "float", "bytes", "min",
               "max", "sum", "zip", "enumerate", "reversed", "bool", "abs", "round", "bytearray", "chr", "ord", "hex",
               "defaultdict", "namedtuple", "Counter", "OrderedDict", "compile", "join", "dirname", "abspath", "basename",
               "normpath", "realpath", "split", "strip", "encode", "format", "fromhex", "items", "keys", "values", "lower",
               "upper", "Struct", "CFUNCTYPE", "POINTER", "Lock", "Path"}
FINDS_ANY = {"globals", "vars", "dir", "eval", "exec", "getmembers", "__dict__", "__subclasses__", "__import__",
             "import_module", "attrgetter", "methodcaller"}
DEF = (ast.FunctionDef, ast.AsyncFunctionDef)


def _sha(*texts):
    return hashlib.sha256("\0".join(texts).encode("utf-8", "surrogatepass")).hexdigest()[:24]


def _tail(node):
    """The last part of a dotted name: functools.lru_cache(None) -> lru_cache."""
    if isinstance(node, ast.Call):
        node = node.func
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else None


def _quiet(node):
    """Whether working out an expression does nothing but make its value."""
    for n in ast.walk(node):
        if isinstance(n, (ast.Await, ast.Yield, ast.YieldFrom, ast.NamedExpr)):
            return False
        if isinstance(n, ast.Call) and _tail(n) not in QUIET_CALLS:
            return False
    return True


class _Names(ast.NodeVisitor):
    """The names a piece of code mentions, and whether it can find others: 0 no, 1 of its own object's class, 2 any."""

    def __init__(self, *nodes):
        self.names, self.any = set(), 0
        for n in nodes:
            if n is not None:
                self.visit(n)

    def visit_Name(self, n):
        self.names.add(n.id)
        if n.id in FINDS_ANY:
            self.any = 2

    def visit_Attribute(self, n):
        self.names.add(n.attr)
        if n.attr in FINDS_ANY:
            self.any = 2
        self.visit(n.value)

    def visit_Constant(self, n):
        if isinstance(n.value, str) and len(n.value) < 200:
            self.names |= {w for w in n.value.replace(".", " ").replace(",", " ").split() if w.isidentifier()}

    def visit_Global(self, n):
        self.names |= set(n.names)

    visit_Nonlocal = visit_Global

    def visit_ImportFrom(self, n):
        self.names |= {a.name for a in n.names}
        if any(a.name == "*" for a in n.names):
            self.any = 2

    def visit_Call(self, n):
        if _tail(n) in ("getattr", "hasattr") and len(n.args) > 1 and not (
                isinstance(n.args[1], ast.Constant) and isinstance(n.args[1].value, str)):
            own = isinstance(n.args[0], ast.Name) and n.args[0].id in ("self", "cls")
            self.any = max(self.any, 1 if own else 2)
        self.generic_visit(n)


class _NoDocs(ast.NodeTransformer):
    def __init__(self):
        self.docs = []

    def generic_visit(self, node):
        super().generic_visit(node)
        body = getattr(node, "body", None)
        if isinstance(node, (ast.Module, ast.ClassDef, *DEF)) and body and isinstance(body[0], ast.Expr) and \
                isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
            self.docs.append(body[0].value.value)
            node.body = body[1:]
        return node


def _mentions(*nodes):
    v = _Names(*nodes)
    return frozenset(v.names), v.any


def _dump(*nodes):
    return "\n".join(ast.dump(n) for n in nodes if n is not None)


def _def(n, qual, base=False):
    """A function: ("def", its name in the file, its name, may be left out, declaration (digest, mentions), all of it).
    base: its class has bases, whose code may call it by a name nothing here mentions."""
    head = [n.args, *n.decorator_list, n.returns]
    loose = all(_tail(d) in PLAIN_DECORATORS for d in n.decorator_list) and _quiet(n.args) and not base and \
        not (n.name.startswith("__") and n.name.endswith("__"))
    return ("def", qual, n.name, loose, (_sha(type(n).__name__, n.name, _dump(*head)), *_mentions(*head)),
            (_sha(_dump(n)), *_mentions(n)))


def _statement(n):
    """("say", names it gives, may be left out, (digest, mentions)), or None for one that never does anything."""
    if isinstance(n, ast.Pass) or isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant):
        return None
    if isinstance(n, ast.If) and ast.dump(n.test) == _MAIN and not n.orelse:
        return None
    gives, loose = [], False
    if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        targets = n.targets if isinstance(n, ast.Assign) else [n.target]
        flat = [e for t in targets for e in (t.elts if isinstance(t, (ast.Tuple, ast.List)) else [t])]
        flat = [e.value if isinstance(e, ast.Subscript) and _quiet(e.slice) else e for e in flat]
        if all(isinstance(e, ast.Name) for e in flat):
            gives, loose = [e.id for e in flat], n.value is None or _quiet(n.value)
    return ("say", tuple(gives), loose, (_sha(_dump(n)), *_mentions(n)))


_MAIN = ast.dump(ast.parse("if __name__ == '__main__':\n    pass").body[0].test)


def _import(n):
    """("import", [(module, name in it or None, name here)], Python's own?)"""
    if isinstance(n, ast.Import):
        rows = [(a.name, None, a.asname or a.name.split(".")[0]) for a in n.names]
    else:
        rows = [("." * n.level + (n.module or ""), a.name, a.asname or a.name) for a in n.names]
    return ("import", tuple((m, a, b, m.split(".")[0] in sys.stdlib_module_names) for m, a, b in rows))


def _class(n, qual):
    """("class", name in the file, name, may be left out, (digest, mentions) of the head, its parts)"""
    kids = []
    for x in n.body:
        if isinstance(x, DEF):
            kids.append(_def(x, f"{qual}.{x.name}", base=bool(n.bases or n.keywords)))
        elif isinstance(x, ast.ClassDef):
            kids.append(_class(x, f"{qual}.{x.name}"))
        elif isinstance(x, (ast.Import, ast.ImportFrom)):
            kids.append(_import(x))
        elif (s := _statement(x)) is not None:
            kids.append(s)
    head = [*n.bases, *n.keywords, *n.decorator_list]
    known = all(isinstance(b, ast.Name) and hasattr(builtins, b.id) or _tail(b) == "Structure" for b in n.bases)
    loose = known and not n.keywords and all(_tail(d) in PLAIN_DECORATORS for d in n.decorator_list) and all(
        k[0] == "def" and all(_tail(d) in PLAIN_DECORATORS for x in n.body if isinstance(x, DEF) for d in x.decorator_list)
        or k[0] == "say" and k[2] for k in kids)
    return ("class", qual, n.name, loose, (_sha(n.name, _dump(*head)), *_mentions(*head)), tuple(kids))


def parts(source):
    """A source file's parts, in order."""
    tree = ast.parse(source)
    strip = _NoDocs()
    tree = strip.visit(tree)
    out = [("say", ("__doc__",), True, (_sha(*strip.docs), frozenset(), 0))]
    for n in tree.body:
        if isinstance(n, DEF):
            out.append(_def(n, n.name))
        elif isinstance(n, ast.ClassDef):
            out.append(_class(n, n.name))
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            out.append(_import(n))
        elif (s := _statement(n)) is not None:
            out.append(s)
    return tuple(out)


class Seen:
    """The names mentioned, and whether code can find ones it doesn't mention (_Names)."""

    def __init__(self, names=(), any_=0):
        self.names, self.any = set(names), any_

    def add(self, mention):
        _digest, names, any_ = mention
        self.names |= names
        self.any = max(self.any, any_)

    def __eq__(self, other):
        return (self.names, self.any) == (other.names, other.any)

    def state(self):
        return len(self.names), self.any


def _used(items, ran, seen, inside=False):
    """What the parts give: yields (digest, mentions, any)."""
    for it in items:
        kind = it[0]
        if kind == "import":
            for module, name, here, own in it[1]:
                if here in seen.names or name == "*" or seen.any > 1:
                    yield _sha("import", module, str(name), here), frozenset([name] if name else ()), 2 if name == "*" else 0
                elif not own:
                    yield _sha("import", module), frozenset(), 0      # (it still runs that module)
        elif kind == "say":
            _k, gives, loose, mention = it
            if inside or not loose or seen.any > 1 or any(g in seen.names for g in gives):
                yield mention
        elif kind == "def":
            _k, qual, name, loose, head, whole = it
            if qual in ran:
                yield whole
            elif not loose or name in seen.names or seen.any > (0 if inside else 1):
                yield head
        else:
            _k, qual, name, loose, head, kids = it
            if not loose or name in seen.names or seen.any > 1 or any(r.startswith(qual + ".") for r in ran):
                yield head
                yield from _used(kids, ran, seen, True)


def reach(files):
    """files: {any key: (parts, the functions of it that ran)} -> Seen."""
    seen, before = Seen(), None
    while before != seen.state():
        before = seen.state()
        for items, ran in files.values():
            for mention in list(_used(items, ran, seen)):
                seen.add(mention)
    return seen


def digest(items, ran, seen):
    return _sha(str(VERSION), *(d for d, _n, _a in _used(items, ran, seen)))


def unit(qualname):
    """The definition a piece of running code belongs to: "Tiles._get.<locals>.<lambda>" -> "Tiles._get"."""
    return qualname.split(".<locals>")[0]
