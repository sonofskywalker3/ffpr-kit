"""An import inside a function makes its name the function's own: a line above it that reads the module's import of the same
name then stops with "cannot access local variable" (it did in port_ai.snes_ai_data, and only on one mod's data)."""
import ast
import glob
import os
import unittest

TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools")


def early(source):
    """[(function, name, line)]: names a function reads above its own import of them."""
    out = []
    for fn in ast.walk(ast.parse(source)):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        own, todo = [], list(fn.body)
        while todo:                                     # (a nested function has names of its own)
            n = todo.pop()
            own.append(n)
            if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
                todo.extend(ast.iter_child_nodes(n))
        came = {}
        for n in own:
            if isinstance(n, (ast.Import, ast.ImportFrom)):
                for a in n.names:
                    name = a.asname or a.name.split(".")[0]
                    came[name] = min(came.get(name, n.lineno), n.lineno)
        stored = {n.id for n in own if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        out += [(fn.name, n.id, n.lineno) for n in own if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
                and n.id in came and n.id not in stored and n.lineno < came[n.id]]
    return out


class InnerImports(unittest.TestCase):
    def test_what_it_finds(self):
        self.assertEqual(early("import a as S\ndef f():\n    S.x()\n    import a as S\n    S.y()\n"), [("f", "S", 3)])
        self.assertEqual(early("def f():\n    import a as S\n    S.y()\n    def g():\n        S.x()\n"), [])

    def test_no_tool_reads_a_name_above_its_own_import(self):
        found = {}
        for path in glob.glob(os.path.join(TOOLS, "**", "*.py"), recursive=True):
            with open(path, encoding="utf-8-sig") as f:
                hits = early(f.read())
            if hits:
                found[os.path.relpath(path, TOOLS)] = hits
        self.assertEqual(found, {})


if __name__ == "__main__":
    unittest.main()
