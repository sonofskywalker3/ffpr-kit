"""A ROM's own code, run: the judge's requests to the runner (tools/romjudge/runner, the kit's 65816 core).

    rom = Rom(path, "hirom", stubs={0xC24B5A: "rng"}, ram={0x3414: b"\\xff"})
    rom.run([Job(entry=0xC21763, ram={0x00B5: b"\\x02"}, y=8, random=[128], read=[(0x33D0, 20)])])
      -> [Answer(read=[bytes], captured=[[bytes] per time `capture`'s address is reached], ran={watched addresses}, ...)]

Game-free: what the memory means is a game's module (romjudge/ff6.py). The runner is built once per version of its sources
into the temp folder; it needs the .NET SDK, as the plugins do.
"""
import hashlib
import json
import os
import subprocess
import tempfile
from collections import namedtuple
from dataclasses import dataclass, field

HERE = os.path.dirname(os.path.abspath(__file__))
KIT_PR = os.path.normpath(os.path.join(HERE, "..", ".."))
ENGINE = os.path.join(KIT_PR, "plugin", "PrKit", "Engine")
Answer = namedtuple("Answer", "read captured ran steps error trace")


@dataclass
class Job:
    entry: int
    ram: dict = field(default_factory=dict)      # {address: bytes}, over the Rom's
    read: list = field(default_factory=list)     # [(address, length)]
    random: list = field(default_factory=lambda: [128])
    a: int = 0
    x: int = 0
    y: int = 0
    p: int = 0x30                                # the status register: 0x30 for short A, X and Y, 0x20 for short A alone
    far: bool = False
    stop: tuple = ()                             # addresses that end the run, besides the routine's return
    steps: int = 400000
    trace: bool = False                          # the answer names every instruction it ran


def runner():
    """The command that runs the runner, built when its sources changed."""
    sources = [os.path.join(HERE, "runner", f) for f in ("Program.cs", "JudgeRun.csproj")] + [os.path.join(ENGINE, "Cpu65816.cs")]
    stamp = hashlib.sha256()
    for path in sources:
        with open(path, "rb") as f:
            stamp.update(f.read())
    stamp = stamp.hexdigest()[:16]
    out = os.path.join(tempfile.gettempdir(), "ffpr-romjudge", stamp)
    dll = os.path.join(out, "bin", "JudgeRun.dll")
    if not os.path.exists(dll):
        r = subprocess.run(["dotnet", "build", os.path.join(HERE, "runner", "JudgeRun.csproj"), "-c", "Release", "-nologo", "-v", "q",
                            f"-p:KitEngine={ENGINE}", "-o", os.path.join(out, "bin"),
                            f"-p:BaseIntermediateOutputPath={os.path.join(out, 'obj')}{os.sep}"], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError("the ROM runner didn't build:\n" + (r.stdout + r.stderr)[-3000:])
    return ["dotnet", dll]


class Rom:
    def __init__(self, path, mapper="hirom", stubs=None, ram=None, fill=0, random_table=None):
        self.path, self.mapper = os.path.abspath(path), mapper
        self.stubs, self.ram, self.fill, self.random_table = dict(stubs or {}), dict(ram or {}), fill, random_table

    def run(self, jobs, watch=(), capture=None):
        watch = list(watch)
        q = {"rom": self.path, "mapper": self.mapper, "fill": self.fill, "ram": _ram(self.ram),
             "stubs": {f"{a:X}": what for a, what in self.stubs.items()}, "watch": [f"{a:X}" for a in watch],
             "capture": {f"{a:X}": [[f"{b:X}", n] for b, n in reads] for a, reads in (capture or {}).items()},
             "jobs": [{"entry": f"{j.entry:X}", "far": j.far, "ram": _ram(j.ram), "random": list(j.random), "steps": j.steps, "trace": j.trace, "stop": [f"{a:X}" for a in j.stop],
                       "regs": {"a": j.a, "x": j.x, "y": j.y, "p": j.p}, "read": [[f"{a:X}", n] for a, n in j.read]} for j in jobs]}
        if self.random_table:
            q["random"] = {"at": f"{self.random_table[0]:X}", "length": self.random_table[1]}
        with tempfile.TemporaryDirectory() as tmp:
            asked, told = os.path.join(tmp, "request.json"), os.path.join(tmp, "answers.json")
            with open(asked, "w", encoding="utf-8") as f:
                json.dump(q, f)
            r = subprocess.run(runner() + [asked, told], capture_output=True, text=True)
            if r.returncode:
                raise RuntimeError("the ROM runner stopped:\n" + (r.stdout + r.stderr)[-3000:])
            with open(told, encoding="utf-8") as f:
                answers = json.load(f)
        return [Answer([bytes.fromhex(b) for b in a["read"]], [[bytes.fromhex(b) for b in c] for c in a["captured"]], {watch[i] for i in a["ran"]}, a["steps"], a["error"], a["trace"]) for a in answers]


def _ram(ram):
    return {f"{a:X}": bytes(b).hex() for a, b in ram.items()}
