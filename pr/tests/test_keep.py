"""What tools keep between a test run's checkouts (tools/keep.py, tools/keep_code.py): used again only while everything it
came from is the same.

    python -m unittest tests.test_keep -v
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(os.path.dirname(HERE), "tools")
sys.path.insert(0, TOOLS)
import keep_code as C  # noqa: E402

# a small tool: `python tool.py WHAT KEY` prints WHAT()'s answer, kept; each time one is worked out leaves a line in worked.txt
TOOL = '''
import json, os, sys
import keep, helper
def worked(what):
    with open(os.path.join(os.path.dirname(keep.HERE), "worked.txt"), "a") as f:
        f.write(what + "\\n")
def work():
    worked("work")
    with open(os.path.join(os.path.dirname(keep.HERE), "data", "table.json")) as f:
        rows = json.load(f)
    out = os.path.join(os.path.dirname(keep.HERE), "scratch.txt")
    with open(out, "w") as f:
        f.write("x")
    with open(out) as f:
        f.read()
    return [helper.double(rows["n"]), helper.other.LIMIT, os.path.exists(os.path.join(keep.HERE, "never.json")),
            os.environ.get("PRKIT_SETTING") or os.getenv("A_MODS_SETTING")]
def remembered():
    return helper.once()
def shells():
    import subprocess
    worked("shells")
    subprocess.run([sys.executable, "-c", ""])
    return 1
def slow():
    import time
    worked("slow")
    time.sleep(1.5)
    return 7
def inner():
    worked("inner")
    return helper.double(3)
def outer():
    worked("outer")
    return [keep.get("inner", 1, inner), keep.apart("work", "k", "tool", "work")]
def beside():
    worked("beside")
    return keep.get("inner", 1, inner)
if __name__ == "__main__":
    helper.once()       # (this process remembers it: the one that works it out must not)
    print(json.dumps(keep.apart(sys.argv[1], sys.argv[2], "tool", sys.argv[1])))
'''
HELPER = '''
import functools
import other
UNUSED = 5
def double(n):
    import deep
    return deep.times(n, 2)
@functools.lru_cache(None)
def once():
    import deep
    return deep.times(5, 5)
def unused():
    return 1
'''
DEEP = "def times(a, b):\n    return a * b\n"


@unittest.skipUnless(hasattr(sys, "monitoring"), "this Python can't record what runs")
class Keep(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="keep-test-", dir=os.path.dirname(HERE))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.one = self.checkout("one")

    def checkout(self, name):
        pr = os.path.join(self.tmp, name, "pr")
        os.makedirs(os.path.join(pr, "tools"))
        os.makedirs(os.path.join(pr, "data"))
        for n in ("keep.py", "keep_code.py"):
            shutil.copy2(os.path.join(TOOLS, n), os.path.join(pr, "tools"))
        self.write(pr, "tools/prdata.py", 'import os\nROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n'
                                          'VANILLA = os.path.join(ROOT, "vanilla")\n')
        self.write(pr, "tools/tool.py", TOOL)
        self.write(pr, "tools/helper.py", HELPER)
        self.write(pr, "tools/other.py", "LIMIT = 9\n")
        self.write(pr, "tools/deep.py", DEEP)
        self.write(pr, "data/table.json", '{"n": 4}')
        return pr

    def write(self, pr, rel, text):
        with open(os.path.join(pr, *rel.split("/")), "w", encoding="utf-8") as f:
            f.write(text)

    def run_tool(self, pr, what="work", key="k", **env):
        """-> ([what was worked out], the answer)"""
        log = os.path.join(pr, "worked.txt")
        if os.path.exists(log):
            os.remove(log)
        env = dict({k: v for k, v in os.environ.items() if not k.startswith("PRKIT_")}, PRKIT_KEEP=os.path.join(self.tmp, "kept"), **env)
        p = subprocess.run([sys.executable, "-B", os.path.join(pr, "tools", "tool.py"), what, key], capture_output=True,
                           text=True, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        worked = []
        if os.path.exists(log):
            with open(log) as f:
                worked = f.read().split()
        return worked, json.loads(p.stdout)

    def test_another_checkout_reads_it(self):
        self.assertEqual(self.run_tool(self.one), (["work"], [8, 9, False, None]))
        self.assertEqual(self.run_tool(self.one), ([], [8, 9, False, None]))
        two = self.checkout("two")
        shutil.rmtree(os.path.dirname(self.one))
        self.assertEqual(self.run_tool(two), ([], [8, 9, False, None]))
        self.assertEqual(self.run_tool(two, key="another")[0], ["work"])

    def test_every_input_that_changes_works_it_out_again(self):
        self.run_tool(self.one)
        for rel, text, want in (("tools/deep.py", "def times(a, b):\n    return a * b + 1\n", [9, 9, False, None]),   # called
                                ("tools/other.py", "LIMIT = 10\n", [9, 10, False, None]),               # a constant only
                                ("data/table.json", '{"n": 5}', [11, 10, False, None]),                 # data
                                ("tools/never.json", "", [11, 10, True, None])):                        # looked for in vain
            with self.subTest(rel):
                self.write(self.one, rel, text)
                self.assertEqual(self.run_tool(self.one), (["work"], want))
                self.assertEqual(self.run_tool(self.one), ([], want))
        self.assertEqual(self.run_tool(self.one, PRKIT_SETTING="x"), (["work"], [11, 10, True, "x"]))
        self.assertEqual(self.run_tool(self.one, A_MODS_SETTING="y"), (["work"], [11, 10, True, "y"]))
        self.assertEqual(self.run_tool(self.one, NOBODY_READS="z"), ([], [11, 10, True, None]))
        self.assertEqual(self.run_tool(self.one), ([], [11, 10, True, None]))

    def test_what_it_never_reached_changes_nothing(self):
        self.run_tool(self.one)
        self.write(self.one, "tools/stranger.py", "x = 2\n")
        self.write(self.one, "tools/helper.py", '"""Said anew."""\n' + HELPER.replace("return 1", "return 2").replace(
            "UNUSED = 5", "UNUSED = 6\nNEW = [1]") + "def more():\n    return 3\n")
        self.assertEqual(self.run_tool(self.one)[0], [])

    def test_back_to_an_older_version_finds_the_older_value(self):
        self.run_tool(self.one)
        self.write(self.one, "data/table.json", '{"n": 5}')
        self.run_tool(self.one)
        self.write(self.one, "data/table.json", '{"n": 4}')
        self.assertEqual(self.run_tool(self.one), ([], [8, 9, False, None]))

    def test_an_inner_values_inputs_are_the_outer_ones(self):
        self.assertEqual(self.run_tool(self.one, "outer")[0], ["outer", "inner", "work"])
        self.assertEqual(self.run_tool(self.one, "beside"), (["beside"], 6))        # (the inner one, worked out on the way)
        self.assertEqual(self.run_tool(self.one)[0], [])
        self.write(self.one, "data/table.json", '{"n": 5}')                         # (only the innermost read it)
        self.assertEqual(self.run_tool(self.one, "outer"), (["outer", "work"], [6, [10, 9, False, None]]))
        self.write(self.one, "tools/deep.py", "def times(a, b):\n    return a * b + 1\n")
        self.assertEqual(self.run_tool(self.one, "outer")[1], [7, [11, 9, False, None]])
        self.assertEqual(self.run_tool(self.one, "beside")[1], 7)

    def test_it_sees_what_the_process_that_asks_remembers(self):
        self.assertEqual(self.run_tool(self.one, "remembered")[1], 25)
        self.write(self.one, "tools/deep.py", "def times(a, b):\n    return a * b + 1\n")
        self.assertEqual(self.run_tool(self.one, "remembered")[1], 26)

    def test_one_that_starts_a_program_is_no_value(self):
        p = subprocess.run([sys.executable, "-B", os.path.join(self.one, "tools", "tool.py"), "shells", "k"], capture_output=True,
                           text=True, env=dict(os.environ, PRKIT_KEEP=os.path.join(self.tmp, "kept")))
        self.assertIn("starts another program", p.stderr)

    def test_two_at_once_work_it_out_once(self):
        from concurrent.futures import ThreadPoolExecutor
        two = self.checkout("two")
        with ThreadPoolExecutor(2) as ex:
            got = list(ex.map(lambda pr: self.run_tool(pr, "slow"), (self.one, two)))
        self.assertEqual(sorted(got), [([], 7), (["slow"], 7)])

    def test_half_a_file_is_no_value(self):
        self.run_tool(self.one)
        kept = os.path.join(self.tmp, "kept")
        for n in os.listdir(kept):
            if n.endswith(".pickle"):
                with open(os.path.join(kept, n), "r+b") as f:
                    f.truncate(40)
        self.assertEqual(self.run_tool(self.one), (["work"], [8, 9, False, None]))


class Code(unittest.TestCase):
    """What of a source file counts (keep_code), change by change. `run` ran, and so did Shape.area."""
    SOURCE = '''
        import os
        import re
        from other import LIMIT as TOP, far
        BASE = 2
        TABLE = {"a": 1}
        PATTERN = re.compile("x")
        SPARE = 7
        def run(n):
            """Says what it does."""
            return helper(n) + BASE + Shape(n).area() + len(TABLE) + TOP
        def helper(n, by=1):
            return n if n else late(n)
        def late(n):
            return n - 1
        def idle():
            return SPARE
        class Shape:
            sides = 4
            def __init__(self, n):
                self.n = n
            def area(self):
                return self.n
            def turn(self):
                return 1
        class Loose:
            def nothing(self):
                return 1
        class Heir(dict):
            def take(self):
                return 1
        def uses_heir():
            return Heir()
        '''
    RAN = {"run", "helper", "Shape.__init__", "Shape.area"}

    def same(self, change, source=None, ran=None):
        old = textwrap.dedent(source or self.SOURCE)
        new = change(old)
        self.assertNotEqual(old, new, "the change changed nothing")
        ran = ran or self.RAN
        seen = C.reach({1: (C.parts(old), ran)})
        return C.digest(C.parts(old), ran, seen) == C.digest(C.parts(new), ran, seen)

    def swap(self, a, b):
        return lambda s: s.replace(a, b)

    def test_changes_it_can_see(self):
        for a, b in (("+ BASE", "- BASE"),                                      # what ran
                     ("return self.n\n", "return self.n * 2\n"),                # a method that ran
                     ("BASE = 2", "BASE = 3"),                                  # a constant it uses
                     ('{"a": 1}', '{"a": 1, "b": 2}'),
                     ("LIMIT as TOP", "OTHER as TOP"),
                     ("from other", "from another"),                            # a module that runs
                     ("def late(n):", "def late(n, m):"),                       # how a function it names is declared
                     ("sides = 4", "sides = 5"),                                # its class's own values
                     ("def area(self)", "def __len__(self):\n        return 0\n    def area(self)"),     # a call Python makes
                     ("class Shape:", "class Shape(Loose):"),
                     ("import os\n", "import os\nos.chdir('x')\n"),             # what a module does when it loads
                     ("import os\n", "import os\nimport mine\n"),
                     ("SPARE = 7", "SPARE = 7\nBASE = 9"),                      # one of its names again
                     ("SPARE = 7", "SPARE = 7\ndef len(x):\n    return 0"),     # a name of Python's it uses
                     ("def idle():", "@register\ndef idle():"),                 # a decorator can do anything
                     ("def idle():", "def idle(x=register()):"),
                     ("SPARE = 7", "SPARE = register(7)")):
            with self.subTest(f"{a!r} -> {b!r}"):
                self.assertFalse(self.same(self.swap(a, b)))

    def test_changes_it_cannot_see(self):
        for a, b in (("return n - 1", "return n - 2"),                          # what didn't run
                     ("return SPARE", "return 0"),
                     ("def idle():", "def idle(x):"),
                     ("def turn(self):\n        return 1", "def turn(self):\n        return 2"),
                     ("def turn(self)", "def spin(self):\n        return 3\n    def turn(self)"),
                     ("SPARE = 7", "SPARE = 8"),
                     ("SPARE = 7", "SPARE = 7\nFRESH = (1, 2)\ndef brand_new(x):\n    return x\nclass Fresh:\n    x = 1"),
                     ("class Loose:\n    def nothing(self):\n        return 1\n", ""),
                     ("Says what it does.", "Says it."),
                     ("import os\n", "# a word\nimport os, json\n\n"),
                     ("def run(n):", 'if __name__ == "__main__":\n    print(1)\ndef run(n):')):
            with self.subTest(f"{a!r} -> {b!r}"):
                self.assertTrue(self.same(self.swap(a, b)))

    def test_a_name_in_a_text_is_mentioned(self):
        add = lambda s: s + "def extra():\n    return 1\n"  # noqa: E731
        self.assertTrue(self.same(add, "def run(m):\n    return 1\n", {"run"}))
        self.assertFalse(self.same(add, "def run(m):\n    return hasattr(m, 'extra')\n", {"run"}))

    def test_code_that_finds_names_sees_them_all(self):
        add = lambda s: s + "def extra():\n    return 1\n"  # noqa: E731
        for how in ("globals()['ex' + n]", "getattr(m, 'ex' + n)", "vars(m)", "m.__dict__", "eval(n)"):
            with self.subTest(how):
                self.assertFalse(self.same(add, f"def run(m, n):\n    return {how}\n", {"run"}))
        source = "class A:\n    def go(self, n):\n        return getattr(self, n)\n"
        self.assertTrue(self.same(add, source, {"A.go"}))       # (its own class's names only)
        self.assertFalse(self.same(lambda s: s + "    def more(self):\n        return 1\n", source, {"A.go"}))

    def test_a_method_a_base_may_call(self):
        ran = self.RAN | {"uses_heir"}
        self.assertFalse(self.same(self.swap("def take(self)", "def given(self):\n        return 2\n    def take(self)"), ran=ran))
        self.assertTrue(self.same(self.swap("def take(self):\n        return 1", "def take(self):\n        return 2"), ran=ran))

    def test_names_reach_across_files(self):
        one = C.parts("import two\ndef run():\n    return two.VALUE\n")
        two = lambda n: C.parts(f"STEP = {n}\nVALUE = STEP + 1\nOTHER = {n}\n")  # noqa: E731
        ran = frozenset({"run"})
        seen = C.reach({1: (one, ran), 2: (two(1), frozenset())})
        self.assertIn("STEP", seen.names)
        self.assertNotIn("OTHER", seen.names)
        self.assertNotEqual(C.digest(two(1), frozenset(), seen), C.digest(two(2), frozenset(), seen))


if __name__ == "__main__":
    unittest.main()
