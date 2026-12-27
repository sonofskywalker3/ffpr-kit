"""What took a tool long to work out, kept between a test run's checkouts.

A test run makes each mod's checkout afresh, so what the tools keep beside it (pr/cache, build/sprites/tiers_cache) was
worked out again every time, minutes of it. With PRKIT_KEEP set (the test runner gives each mod a folder):

    keep.get("tier_captures", key, compute)       compute()'s value, or the one kept for the same key and inputs
    keep.apart("tiles", key, "snes_rooms", "learned", m)    the same for snes_rooms.learned(m), worked out in a process
                                                  of its own: for code that remembers what it worked out earlier (what
                                                  is remembered doesn't run again, and wouldn't be recorded)

The inputs are recorded while compute() runs, not listed by hand: every source file a function of which ran, the modules
those import (a constant is read without a call), every other file opened, there or not, and every folder listed, but the
game's own data (`key` says which game files: vcache.stamp(), a ROM's digest), every library loaded. A kept value is used
only while each of them is as it was: one changed line in any of them works it out again. What compute() writes is no
input. One that starts another program isn't kept (what that reads isn't seen); one that depends on anything else (the
environment, the clock) must not come here.

Two processes that want the same value at once (a mod's port and its audit's) work it out once: the second waits.

Without PRKIT_KEEP (a modder's checkout, a player's PC), or on a Python too old to record (before 3.12): on() is False and
the tools keep what they always kept, where they always did.
"""
import ast
import functools
import glob
import hashlib
import os
import pickle
import subprocess
import sys
import sysconfig
import tempfile
import time

KEPT = 16           # values kept per name and key (each mod's, and older tools'): the least recently used go
WAIT = 900          # seconds another process may take over a value before it's worked out here too
FORMAT = 1
HERE = os.path.dirname(os.path.abspath(__file__))
_recording = []     # the _Records of the compute()s under way, the innermost last
_hooked = False
_ours = False       # this module's own helper process is being started


def on():
    return bool(os.environ.get("PRKIT_KEEP")) and hasattr(sys, "monitoring")


def recording():
    """Whether a value to keep is being worked out: what it reads then must be told apart by its inputs too."""
    return bool(_recording)


@functools.lru_cache(None)
def _outside():
    """Folders whose files are no input: Python's own, and the game's data (the key names it)."""
    import prdata as P
    out = {sysconfig.get_paths()[k] for k in ("stdlib", "platstdlib", "purelib", "platlib")} | {sys.base_prefix, sys.prefix}
    out |= {P.VANILLA, os.environ["PRKIT_KEEP"]}
    return tuple(os.path.normcase(os.path.realpath(p)) + os.sep for p in out)


def _note(path, made=False):
    if _recording and isinstance(path, (str, os.PathLike)):
        path = os.path.abspath(os.fspath(path))
        if os.sep + "__pycache__" not in path:
            for r in _recording:
                if made:
                    r.made.add(path)
                elif path not in r.made:
                    r.files.add(path)


def _hook(event, args):
    if not _recording:
        return
    if event == "open":
        path, mode, flags = args
        _note(path, made=bool(set(mode) & set("wxa+")) if mode else
              bool((flags or 0) & (os.O_WRONLY | os.O_RDWR | os.O_CREAT)))
    elif event == "os.rename":
        _note(args[1], made=True)
    elif event in ("os.listdir", "os.scandir"):
        if args[0] is not None and args[0] not in sys.path:     # (the import system looks through those)
            _note(args[0])
    elif event == "ctypes.dlopen":
        _note(args[0])
    elif event in ("subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.startfile"):
        for r in _recording:
            r.blind = r.blind or not _ours


class _Record:
    """The files a stretch of code runs from and reads."""

    def __enter__(self):
        global _hooked
        if not _hooked:
            sys.addaudithook(_hook)     # (for the process's life: it does nothing while nothing is recorded)
            _hooked = True
        self.files, self.made, self.blind = set(), set(), False
        _recording.append(self)
        self.tool = None
        if len(_recording) == 1:
            m = sys.monitoring
            self.tool = next(i for i in (4, 3, 5) if m.get_tool(i) is None)
            m.use_tool_id(self.tool, "prkit keep")

            def start(code, _offset):
                if not code.co_filename.startswith("<"):
                    _note(code.co_filename)
                return m.DISABLE        # (each function once)
            m.register_callback(self.tool, m.events.PY_START, start)
            m.register_callback(self.tool, m.events.PY_RESUME, start)
            m.set_events(self.tool, m.events.PY_START | m.events.PY_RESUME)
            m.restart_events()
        else:
            sys.monitoring.restart_events()     # (what the outer one has seen, this one hasn't)
        return self

    def __exit__(self, *_exc):
        _recording.pop()
        if self.tool is not None:
            sys.monitoring.set_events(self.tool, 0)
            sys.monitoring.free_tool_id(self.tool)


@functools.lru_cache(None)
def _imports(path, inside):
    """The files of these tools and of the mod's that a source imports. inside: also by a function of it."""
    try:
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read())
    except (OSError, SyntaxError, ValueError):
        return ()
    if inside:
        nodes = list(ast.walk(tree))
    else:
        nodes, todo = [], list(tree.body)
        while todo:
            n = todo.pop()
            nodes.append(n)
            if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                todo += ast.iter_child_nodes(n)
    names = set()
    for n in nodes:
        if isinstance(n, ast.Import):
            names |= {(0, a.name) for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            names |= {(n.level, n.module or "")} | {(n.level, f"{n.module or ''}.{a.name}".strip(".")) for a in n.names}
    out = set()
    for level, name in names:
        top = os.path.dirname(path)
        for _ in range(level - 1):
            top = os.path.dirname(top)
        for root in ((top,) if level else dict.fromkeys((top, HERE))):
            parts = [p for p in name.split(".") if p]
            for i in range(1, len(parts) + 1):
                at = os.path.join(root, *parts[:i])
                out |= {p for p in (at + ".py", os.path.join(at, "__init__.py")) if os.path.exists(p)}
    return tuple(sorted(out))


def _inputs(files):
    """The recorded files and what the sources among them import: a module's constants come from its own top level, so
    what that imports counts too, all the way."""
    out = {f for f in files if not os.path.normcase(os.path.realpath(f)).startswith(_outside())}
    todo = [i for f in out if f.endswith(".py") for i in _imports(f, True)]
    while todo:
        f = todo.pop()
        if f not in out:
            out.add(f)
            todo += _imports(f, False)
    return out


def _sha(path):
    """What a file holds or a folder lists, None when it isn't there."""
    if os.path.isdir(path):
        return hashlib.sha256("\n".join(sorted(n for n in os.listdir(path) if n != "__pycache__")).encode()).hexdigest()
    try:
        st = os.stat(path)
    except OSError:
        return None
    return _digest(path, st.st_mtime_ns, st.st_size)


@functools.lru_cache(None)
def _digest(path, _mtime, _size):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def _name(path):
    """A file as every checkout names it: relative to the kit's folder, to the mod's or to neither."""
    import prdata as P
    for tag, root in (("kit", os.path.dirname(os.path.dirname(HERE))), ("mod", os.path.dirname(os.path.abspath(P.ROOT)))):
        if os.path.normcase(path).startswith(os.path.normcase(root) + os.sep):
            return tag, os.path.relpath(path, root).replace(os.sep, "/")
    return "", path


def _path(tag, rel):
    import prdata as P
    root = {"kit": os.path.dirname(os.path.dirname(HERE)), "mod": os.path.dirname(os.path.abspath(P.ROOT))}.get(tag)
    return os.path.join(root, *rel.split("/")) if root else rel


class _Lock:
    """A file only one process holds at a time; the system lets go of it when that process ends, however it ends."""

    def __init__(self, path):
        self.path, self.file = path, None

    def __enter__(self):
        end = time.time() + WAIT
        while self.file is None and time.time() < end:
            f = None
            try:
                f = open(self.path, "ab")
                f.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.file = f
            except OSError:
                if f:
                    f.close()
                time.sleep(.2)
        return self

    def __exit__(self, *_exc):
        if self.file:
            if os.name == "nt":
                import msvcrt
                self.file.seek(0)
                msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
            self.file.close()


def get(name, key, compute):
    """compute()'s value (one pickle can hold), or the one kept under `name` for this key and unchanged inputs."""
    root = os.environ["PRKIT_KEEP"]
    os.makedirs(root, exist_ok=True)
    stem = os.path.join(root, f"{name}-{hashlib.sha256(repr((FORMAT, key)).encode()).hexdigest()[:16]}-")
    found, value = _kept(stem)
    if found:
        return value
    with _Lock(stem + "lock"):
        found, value = _kept(stem)      # (another process may just have worked it out)
        return value if found else _work_out(stem, compute)


def _kept(stem):
    """(True, the value kept for `stem` whose inputs are all as they were) or (False, None)."""
    for path in _files(stem):
        try:
            with open(path, "rb") as f:
                inputs = pickle.load(f)
                if any(_sha(_path(t, r)) != h for (t, r), h in inputs.items()):
                    continue
                value = pickle.load(f)
            os.utime(path)
        except (OSError, EOFError, pickle.UnpicklingError):
            continue                    # (half a file, or tidied away by another process)
        for t, r in inputs:             # (what an outer compute() stands on, too)
            _note(_path(t, r))
        return True, value
    return False, None


def _files(stem):
    """The files kept for `stem`, the last used first."""
    def used(p):
        try:
            return -os.path.getmtime(p)
        except OSError:
            return 0
    return sorted(glob.glob(glob.escape(stem) + "*.pickle"), key=used)


def _work_out(stem, compute):
    with _Record() as rec:
        value = compute()
    if rec.blind:
        return value
    inputs = {_name(f): _sha(f) for f in _inputs(rec.files - rec.made)}
    path = stem + hashlib.sha256(repr(sorted(inputs.items(), key=repr)).encode()).hexdigest()[:16] + ".pickle"
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "wb") as f:
            pickle.dump(inputs, f, protocol=pickle.HIGHEST_PROTOCOL)
            pickle.dump(value, f, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, path)
        for old in _files(stem)[KEPT:]:
            os.remove(old)
    except OSError:
        pass
    return value


def apart(name, key, module, function, *args):
    """get() of module.function(*args), worked out in a fresh process where nothing is remembered yet."""
    def compute():
        global _ours
        fd, out = tempfile.mkstemp(prefix="keep_", suffix=".pickle")
        os.close(fd)
        _ours = True
        try:
            p = subprocess.run([sys.executable, "-B", "-X", "utf8", os.path.abspath(__file__), "_apart", module, function,
                                out], input=pickle.dumps(args), cwd=os.getcwd(), capture_output=True)
            if p.returncode:
                raise RuntimeError(f"{module}.{function}: {p.stderr.decode('utf-8', 'replace')[-1500:]}")
            with open(out, "rb") as f:
                value, files = pickle.load(f)
        finally:
            _ours = False
            os.remove(out)
        for path in files:
            _note(path)
        return value
    return get(name, key, compute)


def _main(module, function, out):
    import importlib
    args = pickle.load(sys.stdin.buffer)
    me = importlib.import_module("keep")        # (the one the tools import, not this __main__)
    with me._Record() as rec:
        value = getattr(importlib.import_module(module), function)(*args)
    if rec.blind:
        raise SystemExit(f"{module}.{function} starts another program: it can't be kept")
    with open(out, "wb") as f:
        pickle.dump((value, sorted(rec.files - rec.made)), f, protocol=pickle.HIGHEST_PROTOCOL)


if __name__ == "__main__" and sys.argv[1:2] == ["_apart"]:
    sys.path.insert(0, HERE)
    _main(*sys.argv[2:5])
