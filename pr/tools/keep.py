"""What took a tool long to work out, kept between a test run's checkouts.

A test run makes each mod's checkout afresh, so what the tools keep beside it (pr/cache, build/sprites/tiers_cache) was
worked out again every time, minutes of it. With PRKIT_KEEP set (the test runner names a folder):

    keep.apart("room_tiles", key, "snes_rooms", "_learn_apart", what)

is snes_rooms._learn_apart(what), or the value kept for the same key and inputs. It is worked out in a process of its own,
which starts knowing nothing (what a process remembers doesn't run again, and wouldn't be seen), and all it stands on is
recorded there, not listed by hand:
  - the source: every function that ran and what those can see of their files (keep_code.py), of every module loaded
  - every other file opened or asked for (os.path.exists), there or not, every folder listed, every library loaded; but
    not the game's own data: `key` says which game files (vcache.stamp(), a ROM's digest)
  - the environment variables the tools' own code reads (not what Python and its packages read for themselves)
A kept value is used only while each of them is as it was. What the function writes is no input. One that starts another
program isn't kept (what that reads isn't seen); one that depends on anything else (the clock) must not come here.

    keep.get(name, key, compute)

is for a value worked out on the way to one of those: kept by itself too, so that the next one finds it. Anywhere else it
just calls compute().

Two processes that want the same value at once (a mod's port and its audit's) work it out once: the second waits.

Without PRKIT_KEEP (a modder's checkout, a player's PC), or on a Python too old to record (before 3.12): on() is False and
the tools keep what they always kept, where they always did.
"""
import functools
import glob
import hashlib
import os
import pickle
import sys
import time

KEPT = 16           # values kept per name and key (each mod's, and older tools'): the least recently used go
WAIT = 900          # seconds another process may take over a value before it's worked out here too
FORMAT = 2, sys.version_info[:3]
NO_INPUT = ("PRKIT_KEEP", "PRKIT_AUDIT_JOBS")    # environment variables that change no value
HERE = os.path.dirname(os.path.abspath(__file__))
_record = None      # this process's _Record: only one that works out a value to keep has one


def on():
    return bool(os.environ.get("PRKIT_KEEP")) and hasattr(sys, "monitoring")


def recording():
    """Whether this process works out a value to keep."""
    return _record is not None


# --- what is recorded ------------------------------------------------------------------------------------------------

class _Record:
    """Everything this process runs and reads, from its first step on."""

    def __init__(self):
        self.ran, self.files, self.asked, self.made, self.env, self.blind = {}, set(), set(), set(), set(), False
        self.quiet = False
        m = sys.monitoring
        self.tool = next(i for i in (4, 3, 5) if m.get_tool(i) is None)
        m.use_tool_id(self.tool, "prkit keep")

        def start(code, _offset):
            if code.co_filename[:1] != "<":
                self.ran.setdefault(code.co_filename, set()).add(code.co_qualname)
            return m.DISABLE        # (each function once)
        m.register_callback(self.tool, m.events.PY_START, start)
        m.set_events(self.tool, m.events.PY_START)
        sys.addaudithook(self.event)
        for name in ("exists", "lexists", "isfile", "isdir"):
            setattr(os.path, name, self.asking(getattr(os.path, name)))
        read = os._Environ.__getitem__

        pythons = _pythons()

        def getitem(environ, key):
            if isinstance(key, str) and not self.quiet:
                f = sys._getframe(1)
                while f and f.f_code.co_filename in ("<frozen os>", "<frozen _collections_abc>", os.__file__):   # (.get, os.getenv)
                    f = f.f_back
                if f and f.f_code.co_filename[:1] != "<" and not _norm(f.f_code.co_filename).startswith(pythons):
                    self.env.add(key.upper())
            return read(environ, key)
        os._Environ.__getitem__ = getitem

    def asking(self, real):
        @functools.wraps(real)
        def ask(path):
            if isinstance(path, (str, os.PathLike)) and not self.quiet:
                self.asked.add(os.path.abspath(os.fspath(path)))
            return real(path)
        return ask

    def note(self, path, made=False):
        if not isinstance(path, (str, os.PathLike)):
            return
        path = os.path.abspath(os.fspath(path))
        if made:
            self.made.add(path)
        elif path not in self.made:
            self.files.add(path)

    def event(self, event, args):
        if self.quiet or event[:4] not in ("open", "os.r", "os.l", "os.s", "os.m", "os.e", "ctyp", "subp"):
            return
        if event == "open":
            path, mode, flags = args
            if sys._getframe(1).f_code.co_filename.startswith("<frozen importlib"):
                return              # (Python loading a module: its source is taken from sys.modules)
            self.note(path, made=bool(set(mode) & set("wxa+")) if mode else
                      bool((flags or 0) & (os.O_WRONLY | os.O_RDWR | os.O_CREAT)))
        elif event == "os.mkdir":
            self.note(args[0], made=True)
        elif event == "os.rename":
            self.note(args[1], made=True)
        elif event in ("os.listdir", "os.scandir"):
            if not sys._getframe(1).f_code.co_filename.startswith("<frozen importlib"):
                self.note(args[0] if args[0] is not None else ".")
        elif event == "ctypes.dlopen":
            self.note(args[0])
        elif event in ("subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.startfile"):
            self.blind = True


def _norm(path):
    return os.path.normcase(os.path.realpath(path))


@functools.lru_cache(None)
def _pythons():
    """Python's own folders and its packages'."""
    import site
    import sysconfig
    out = {sysconfig.get_paths()[k] for k in ("stdlib", "platstdlib", "purelib", "platlib")} | {sys.base_prefix, sys.prefix}
    return tuple(_norm(p) + os.sep for p in out | {site.getusersitepackages()} if p)


@functools.lru_cache(None)
def _outside():
    """Folders whose files are no input: Python's own, and the game's data (the key names it)."""
    import prdata as P
    return _pythons() + tuple(_norm(p) + os.sep for p in (P.VANILLA, os.environ["PRKIT_KEEP"]) if p)


@functools.lru_cache(None)
def _roots():
    import prdata as P
    return ("kit", os.path.dirname(os.path.dirname(HERE))), ("mod", os.path.dirname(os.path.abspath(P.ROOT)))


def _name(path):
    """A file as every checkout names it: relative to the kit's folder, to the mod's or to neither."""
    for tag, root in _roots():
        if os.path.normcase(path + os.sep).startswith(os.path.normcase(root) + os.sep):
            return tag, os.path.relpath(path, root).replace(os.sep, "/")
    return "", path


def _path(tag, rel):
    root = dict(_roots()).get(tag)
    return os.path.normpath(os.path.join(root, *rel.split("/"))) if root else rel


# --- what each input is now ------------------------------------------------------------------------------------------

def _state(tag, path):
    """What a file holds or a folder lists, None when it isn't there. (A file of neither the kit nor the mod, the game's
    bundles, an emulator, goes by its size and time.)"""
    if os.path.isdir(path):
        return hashlib.sha256("\n".join(sorted(n for n in os.listdir(path) if n != "__pycache__")).encode()).hexdigest()
    try:
        st = os.stat(path)
        return _digest(path, st.st_mtime_ns, st.st_size) if tag else (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


@functools.lru_cache(None)
def _digest(path, _mtime, _size):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _env(name):
    """An environment variable's value, a checkout's own folders by name."""
    value = os.environ.get(name)
    for tag, root in _roots() if value else ():
        value = value.replace(root, f"<{tag}>").replace(root.replace(os.sep, "/"), f"<{tag}>")
    return value


def _parts(path):
    """keep_code.parts of a source file, worked out once for each content; None when it isn't there."""
    try:
        st = os.stat(path)
        return _parts_of(path, st.st_mtime_ns, st.st_size)
    except OSError:
        return None


@functools.lru_cache(None)
def _parts_of(path, mtime, size):
    import keep_code
    at = os.path.join(os.environ["PRKIT_KEEP"], "code", f"{_digest(path, mtime, size)}-{keep_code.VERSION}.pickle")
    try:
        with open(at, "rb") as f:
            return pickle.load(f)
    except (OSError, EOFError, pickle.UnpicklingError):
        pass
    with open(path, encoding="utf-8-sig") as f:
        parts = keep_code.parts(f.read())
    _write(at, parts)
    return parts


def _write(path, *values):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "wb") as f:
            for v in values:
                pickle.dump(v, f, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, path)
        return True
    except OSError:                 # (another process has it open: it is the same)
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False


class Inputs:
    """What a kept value stands on. code: {source file: (the functions that ran, its digest)}; seen: the names they mention;
    files, asked, env: {name: what it was}."""

    def __init__(self, code, seen, files, asked, env):
        self.code, self.seen, self.files, self.asked, self.env = code, seen, files, asked, env

    def changed(self):
        """The first input that isn't as it was, or None."""
        import keep_code
        for name, was in self.env.items():
            if _env(name) != was:
                return name
        for at, was in self.asked.items():
            if os.path.exists(_path(*at)) != was:
                return at
        for at, was in self.files.items():
            if _state(at[0], _path(*at)) != was:
                return at
        for at, (ran, was) in self.code.items():
            parts = _parts(_path(*at))
            if parts is None or keep_code.digest(parts, ran, self.seen) != was:
                return at
        return None


def _inputs(rec):
    """What this process has run and read so far, as it is now."""
    import tempfile
    import keep_code
    outside = _outside()
    ours = lambda p: not _norm(p).startswith(outside)  # noqa: E731
    ran = {}
    for path, names in list(rec.ran.items()):
        ran.setdefault(os.path.abspath(path), set()).update(map(keep_code.unit, names))
    for m in list(sys.modules.values()):
        path = getattr(m, "__file__", None)
        if path and path.endswith(".py"):
            ran.setdefault(os.path.abspath(path), set())
    me = {_norm(os.path.join(HERE, n)) for n in ("keep.py", "keep_code.py")}     # (what they do is no part of a value: FORMAT)
    ran = {p: names for p, names in ran.items() if p.endswith(".py") and ours(p) and _norm(p) not in me}
    code = {_name(p): (_parts(p), frozenset(names)) for p, names in ran.items()}
    code = {at: x for at, x in code.items() if x[0] is not None}
    seen = keep_code.reach(code)
    temp = _norm(tempfile.gettempdir()) + os.sep
    made = {_norm(p) for p in rec.made}
    is_made = lambda p: p in made or any(d in made for d in _parents(p))  # noqa: E731
    keepable = lambda p: ours(p) and not is_made(_norm(p)) and not _norm(p).startswith(temp)  # noqa: E731
    files = {_name(p): _state(_name(p)[0], p) for p in list(rec.files) if keepable(p)}
    asked = {_name(p): os.path.exists(p) for p in list(rec.asked) if keepable(p) and _name(p) not in files and
             _name(p) not in code}
    return Inputs({at: (ran, keep_code.digest(parts, ran, seen)) for at, (parts, ran) in code.items()}, seen, files, asked,
                  {n: _env(n) for n in rec.env if n not in NO_INPUT})


def _parents(path):
    while os.path.dirname(path) != path:
        path = os.path.dirname(path)
        yield path


def _note(inputs):
    """A kept value was used here: what it stands on, what is worked out here stands on too."""
    if _record is not None:
        for at, (ran, _digest_) in inputs.code.items():
            _record.ran.setdefault(_path(*at), set()).update(ran)
        _record.files |= {_path(*at) for at in inputs.files}
        _record.asked |= {_path(*at) for at in inputs.asked}
        _record.env |= set(inputs.env)


# --- the kept values -------------------------------------------------------------------------------------------------

class Alone:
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


def _stem(name, key):
    root = os.environ["PRKIT_KEEP"]
    os.makedirs(root, exist_ok=True)
    return os.path.join(root, f"{name}-{hashlib.sha256(repr((FORMAT, key)).encode()).hexdigest()[:16]}-")


def _files(stem):
    """The files kept for `stem`, the last used first."""
    def used(p):
        try:
            return -os.path.getmtime(p)
        except OSError:
            return 0
    return sorted(glob.glob(glob.escape(stem) + "*.pickle"), key=used)


def _kept(stem):
    """(True, the value kept for `stem` whose inputs are all as they were) or (False, None)."""
    for path in _files(stem):
        try:
            with open(path, "rb") as f:
                inputs = pickle.load(f)
                if inputs.changed() is not None:
                    continue
                value = pickle.load(f)
            os.utime(path)
        except (OSError, EOFError, pickle.UnpicklingError, AttributeError):
            continue                    # (half a file, or tidied away by another process)
        _note(inputs)
        return True, value
    return False, None


def _keep(stem, inputs, value):
    what = repr([sorted((at, x[1]) for at, x in inputs.code.items()), sorted(inputs.files.items(), key=repr),
                 sorted(inputs.asked.items()), sorted(inputs.env.items())])
    if _write(f"{stem}{hashlib.sha256(what.encode()).hexdigest()[:16]}.pickle", inputs, value):
        for old in _files(stem)[KEPT:]:
            try:
                os.remove(old)
            except OSError:
                pass


class _Quietly:
    """This module's own reading and writing is nobody's input."""

    def __enter__(self):
        self.was = _record is not None and _record.quiet
        if _record is not None:
            _record.quiet = True

    def __exit__(self, *_exc):
        if _record is not None:
            _record.quiet = self.was


def get(name, key, compute):
    """compute()'s value (one pickle can hold). While a value to keep is worked out: or the one kept under `name` for this
    key and unchanged inputs; it stands on all that process has run until then."""
    if _record is None or not on():
        return compute()
    with _Quietly():
        stem = _stem(name, key)
        found, value = _kept(stem)
    if found:
        return value
    value = compute()
    with _Quietly():
        if not _record.blind:
            _keep(stem, _inputs(_record), value)
    return value


def apart(name, key, module, function, *args):
    """module.function(*args), or the value kept under `name` for this key and unchanged inputs."""
    import subprocess
    import tempfile
    with _Quietly():
        stem = _stem(name, key)
        found, value = _kept(stem)
        if found:
            return value
        with Alone(stem + "lock"):
            found, value = _kept(stem)      # (another process may just have worked it out)
            if found:
                return value
            fd, out = tempfile.mkstemp(prefix="keep_", suffix=".pickle")
            os.close(fd)
            try:
                p = subprocess.run([sys.executable, "-B", "-X", "utf8", os.path.abspath(__file__), "_apart", module, function,
                                    out], input=pickle.dumps((sys.path, args)), cwd=os.getcwd(), capture_output=True)
                if p.returncode:
                    raise RuntimeError(f"{module}.{function}: {p.stderr.decode('utf-8', 'replace')[-1500:]}")
                with open(out, "rb") as f:
                    inputs, value = pickle.load(f), pickle.load(f)
            finally:
                os.remove(out)
            _keep(stem, inputs, value)
        _note(inputs)
        return value


def _main(module, function, out):
    import importlib
    me = importlib.import_module("keep")        # (the one the tools import, not this __main__)
    me._record = rec = _Record()
    sys.path[:], args = pickle.load(sys.stdin.buffer)
    value = getattr(importlib.import_module(module), function)(*args)
    rec.quiet = True
    if rec.blind:
        raise SystemExit(f"{module}.{function} starts another program: it can't be kept")
    if not me._write(out, me._inputs(rec), value):
        raise SystemExit(f"{out}: can't be written")


if __name__ == "__main__" and sys.argv[1:2] == ["_apart"]:
    sys.path.insert(0, HERE)
    _main(*sys.argv[2:5])
