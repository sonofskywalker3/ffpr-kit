"""What tools keep between a test run's checkouts (tools/keep.py): read again only while everything it came from is the
same. Each test runs a small tool in processes of its own, as checkouts do.

    python -m unittest tests.test_keep -v
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
KEEP = os.path.join(os.path.dirname(HERE), "tools", "keep.py")

TOOL = '''
import json, os, sys
import keep, helper
def work(n=1):
    print("worked")
    with open(os.path.join(os.path.dirname(keep.HERE), "data", "table.json")) as f:
        rows = json.load(f)
    out = os.path.join(os.path.dirname(keep.HERE), "scratch.txt")
    with open(out, "w") as f:
        f.write("x")
    with open(out) as f:
        f.read()
    return [helper.double(rows["n"]), helper.other.LIMIT, os.path.exists(os.path.join(keep.HERE, "never.json")), n]
def remembered():
    return helper.once()
def shells():
    import subprocess
    print("worked")
    subprocess.run([sys.executable, "-c", ""])
    return 1
def slow():
    import time
    print("worked")
    time.sleep(2)
    return 7
def outer():
    return [keep.get("inner", 1, work)]
if __name__ == "__main__":
    what = sys.argv[1]
    if what == "apart":
        helper.once()
        got = keep.apart("a", 1, "tool", "remembered")
    else:
        got = keep.get(what, sys.argv[2], globals()[what])
    print(json.dumps(got))
'''
HELPER = '''
import functools
import other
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


@unittest.skipUnless(hasattr(sys, "monitoring"), "this Python can't record what runs")
class Keep(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="keep-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.one = self.checkout("one")

    def checkout(self, name):
        pr = os.path.join(self.tmp, name, "pr")
        os.makedirs(os.path.join(pr, "tools"))
        os.makedirs(os.path.join(pr, "data"))
        shutil.copy2(KEEP, os.path.join(pr, "tools"))
        self.write(pr, "tools/prdata.py", 'import os\nROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n'
                                          'VANILLA = os.path.join(ROOT, "vanilla")\n')
        self.write(pr, "tools/tool.py", TOOL)
        self.write(pr, "tools/helper.py", HELPER)
        self.write(pr, "tools/other.py", "LIMIT = 9\n")
        self.write(pr, "tools/deep.py", "def times(a, b):\n    return a * b\n")
        self.write(pr, "tools/stranger.py", "x = 1\n")
        self.write(pr, "data/table.json", '{"n": 4}')
        return pr

    def write(self, pr, rel, text):
        with open(os.path.join(pr, *rel.split("/")), "w", encoding="utf-8") as f:
            f.write(text)

    def run_tool(self, pr, *args, keep=True):
        env = dict(os.environ)
        env.pop("PRKIT_KEEP", None)
        if keep:
            env["PRKIT_KEEP"] = os.path.join(self.tmp, "kept")
        p = subprocess.run([sys.executable, "-B", os.path.join(pr, "tools", "tool.py"), *(args or ("work", "k"))],
                           capture_output=True, text=True, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        lines = p.stdout.split("\n")
        return "worked" in lines, json.loads(lines[-2])

    def test_another_checkout_reads_it(self):
        self.assertEqual(self.run_tool(self.one), (True, [8, 9, False, 1]))
        self.assertEqual(self.run_tool(self.one), (False, [8, 9, False, 1]))
        two = self.checkout("two")
        self.assertEqual(self.run_tool(two), (False, [8, 9, False, 1]))
        self.assertTrue(self.run_tool(two, "work", "another key")[0])

    def test_every_input_that_changes_works_it_out_again(self):
        self.run_tool(self.one)
        for rel, text, want in (("tools/deep.py", "def times(a, b):\n    return a * b + 1\n", [9, 9, False, 1]),   # called
                                ("tools/other.py", "LIMIT = 10\n", [9, 10, False, 1]),                  # a constant only
                                ("data/table.json", '{"n": 5}', [11, 10, False, 1]),                    # data
                                ("tools/tool.py", TOOL + "\n# touched\n", [11, 10, False, 1])):         # itself
            with self.subTest(rel):
                self.write(self.one, rel, text)
                self.assertEqual(self.run_tool(self.one), (True, want))
                self.assertEqual(self.run_tool(self.one), (False, want))

    def test_what_it_never_touched_changes_nothing(self):
        self.run_tool(self.one)
        self.write(self.one, "tools/stranger.py", "x = 2\n")
        self.assertFalse(self.run_tool(self.one)[0])

    def test_back_to_an_older_version_finds_the_older_value(self):
        self.run_tool(self.one)
        self.write(self.one, "data/table.json", '{"n": 5}')
        self.run_tool(self.one)
        self.write(self.one, "data/table.json", '{"n": 4}')
        self.assertEqual(self.run_tool(self.one), (False, [8, 9, False, 1]))

    def test_an_inner_values_inputs_are_the_outer_ones(self):
        self.run_tool(self.one)                                     # (something else kept: the inner one is worked out here)
        self.run_tool(self.one, "outer", "o")
        self.write(self.one, "data/table.json", '{"n": 5}')
        self.assertEqual(self.run_tool(self.one, "outer", "o")[1], [[10, 9, False, 1]])
        self.write(self.one, "tools/tool.py", TOOL.replace("def outer():", "def outer():\n    pass"))
        self.run_tool(self.one, "outer", "o")                       # (the inner value read, not worked out)
        self.write(self.one, "data/table.json", '{"n": 6}')
        self.assertEqual(self.run_tool(self.one, "outer", "o")[1], [[12, 9, False, 1]])

    def test_a_process_of_its_own_sees_what_was_remembered(self):
        self.assertEqual(self.run_tool(self.one, "apart")[1], 25)
        self.write(self.one, "tools/deep.py", "def times(a, b):\n    return a * b + 1\n")
        self.assertEqual(self.run_tool(self.one, "apart")[1], 26)

    def test_one_that_starts_a_program_is_not_kept(self):
        self.assertTrue(self.run_tool(self.one, "shells", "k")[0])
        self.assertTrue(self.run_tool(self.one, "shells", "k")[0])

    def test_two_at_once_work_it_out_once(self):
        from concurrent.futures import ThreadPoolExecutor
        two = self.checkout("two")
        with ThreadPoolExecutor(2) as ex:
            got = list(ex.map(lambda pr: self.run_tool(pr, "slow", "k"), (self.one, two)))
        self.assertEqual(sorted(got), [(False, 7), (True, 7)])

    def test_half_a_file_is_no_value(self):
        self.run_tool(self.one)
        kept = os.path.join(self.tmp, "kept")
        for n in os.listdir(kept):
            with open(os.path.join(kept, n), "r+b") as f:
                f.truncate(40)
        self.assertEqual(self.run_tool(self.one), (True, [8, 9, False, 1]))


if __name__ == "__main__":
    unittest.main()
