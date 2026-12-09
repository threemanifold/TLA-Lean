"""The services and the assumption tests must not use the model's harness:
they would inherit its picture of the environment instead of checking it."""

import ast
from pathlib import Path

HARNESS = {"eventarc", "sim", "properties", "replay", "gen_traces", "counterexample_to_test", "hypothesis"}
PYTHON = Path(__file__).resolve().parent.parent


def test_no_harness_imports():
    found = []
    for f in sorted([*(PYTHON / "services").glob("*.py"), *(PYTHON / "assumptions").glob("*.py")]):
        for node in ast.walk(ast.parse(f.read_text())):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            found += [f"{f.relative_to(PYTHON)}: {n}" for n in names if n.split(".")[0] in HARNESS]
    assert not found, found
