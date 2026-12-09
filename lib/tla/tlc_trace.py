"""Read TLC's output: counterexample traces and the cfg they were found with.

    states, cycle = parse_trace(Path("generated/X.out").read_text())
    constants, properties = parse_cfg(Path("generated/X.cfg").read_text())

Values become Python values: records and functions dicts (keys as strings),
sequences lists, sets sorted lists, strings and model values str, numbers
int, TRUE/FALSE bool. A function over 1..n prints as a sequence, so it comes
back as a list.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

_TOKEN = re.compile(r'\s*(<<|>>|\|->|:>|@@|"(?:[^"\\]|\\.)*"|-?\d+|[A-Za-z_]\w*|[\[\]{}(),])')


def _tokens(text: str) -> list[str]:
    out, pos, text = [], 0, text.strip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m:
            raise ValueError(f"cannot read TLC value at: {text[pos:pos + 40]!r}")
        out.append(m.group(1))
        pos = m.end()
    return out


def parse_value(text: str) -> Any:
    toks = _tokens(text)
    value, i = _value(toks, 0)
    if i != len(toks):
        raise ValueError(f"trailing input in TLC value: {text!r}")
    return value


def _value(t: list[str], i: int) -> tuple[Any, int]:
    tok = t[i]
    if tok == "<<":
        items, i = _items(t, i + 1, ">>")
        return items, i
    if tok == "{":
        items, i = _items(t, i + 1, "}")
        return sorted(items, key=repr), i
    if tok == "[":  # record: [k |-> v, ...]
        rec, i = {}, i + 1
        while t[i] != "]":
            key, i = t[i], i + 1
            assert t[i] == "|->", t[i]
            rec[key], i = _value(t, i + 1)
            if t[i] == ",":
                i += 1
        return rec, i + 1
    if tok == "(":  # function: (k :> v @@ k :> v)
        fn, i = {}, i + 1
        while t[i] != ")":
            key, i = _value(t, i)
            assert t[i] == ":>", t[i]
            fn[str(key)], i = _value(t, i + 1)
            if t[i] == "@@":
                i += 1
        return fn, i + 1
    if tok.startswith('"'):
        return tok[1:-1].replace('\\"', '"'), i + 1
    if re.fullmatch(r"-?\d+", tok):
        return int(tok), i + 1
    if tok in ("TRUE", "FALSE"):
        return tok == "TRUE", i + 1
    return tok, i + 1  # a model value


def _items(t: list[str], i: int, close: str) -> tuple[list[Any], int]:
    items = []
    while t[i] != close:
        v, i = _value(t, i)
        items.append(v)
        if t[i] == ",":
            i += 1
    return items, i + 1


@dataclass
class State:
    number: int
    action: str  # "Initial predicate", or the name of the action that led here
    vars: dict[str, Any]


def parse_trace(out: str) -> tuple[list[State], int | None]:
    """The (first) error trace in TLC output, and for a lasso the number of
    the state its cycle goes back to (None for a finite trace)."""
    states: list[State] = []
    for block in re.split(r"\n(?=State \d+:)", out):
        m = re.match(r"State (\d+): <([^>\n]*?)(?: line \d+.*)?>", block)
        if not m:
            continue
        n = int(m.group(1))
        if states and n <= states[-1].number:
            break  # a second trace (-continue): keep the first
        vals = {}
        for vm in re.finditer(r"/\\ (\w+) = (.*?)(?=\n/\\ |\n\n|\nState |\Z)", block, re.S):
            vals[vm.group(1)] = parse_value(vm.group(2))
        states.append(State(n, m.group(2).strip(), vals))
    back = re.search(r"Back to state (\d+)", out)
    return states, int(back.group(1)) if back else None


_SECTIONS = {
    "CONSTANT": "CONSTANT", "CONSTANTS": "CONSTANT", "INVARIANT": "INVARIANT", "INVARIANTS": "INVARIANT",
    "PROPERTY": "PROPERTY", "PROPERTIES": "PROPERTY", "SPECIFICATION": "OTHER", "INIT": "OTHER",
    "NEXT": "OTHER", "CHECK_DEADLOCK": "OTHER", "SYMMETRY": "OTHER", "CONSTRAINT": "OTHER",
}


def parse_cfg(cfg: str) -> tuple[dict[str, Any], list[str]]:
    """The constants and the INVARIANT/PROPERTY names of a TLC cfg file."""
    constants: dict[str, Any] = {}
    names: list[str] = []
    section = None
    for line in cfg.splitlines():
        words = line.split()
        if not words:
            continue
        if words[0] in _SECTIONS:
            section = _SECTIONS[words[0]]
            rest = words[1:]
        else:
            rest = words
        if section == "CONSTANT" and "=" in line:
            k, v = line.split("=", 1)
            constants[k.strip()] = parse_value(v)
        elif section in ("INVARIANT", "PROPERTY"):
            names += rest
    return constants, names
