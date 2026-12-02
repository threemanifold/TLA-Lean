"""Print a TLC counterexample as one line per step, showing only what changed.
    python3 trace.py generated/<Name>.out
"""
import re
import sys

text = open(sys.argv[1]).read()
blocks = re.split(r"\n(?=State \d+:)", text)
prev: dict[str, str] = {}
for block in blocks:
    m = re.match(r"State (\d+): <?([^\n>]*)>?", block)
    if not m:
        if "Back to state" in block:
            print("   ... loops back:", re.search(r"Back to state.*", block).group(0))
        continue
    n, action = m.group(1), m.group(2).split(" line")[0]
    vals: dict[str, str] = {}
    for vm in re.finditer(r"/\\ (\w+) = (.*?)(?=\n/\\ |\n\n|\Z)", block, re.S):
        vals[vm.group(1)] = " ".join(vm.group(2).split())
    changed = {k: v for k, v in vals.items() if prev.get(k) != v}
    if n == "1":
        changed = vals
    print(f"{n:>3} {action:<16} " + "  ".join(f"{k}={v}" for k, v in changed.items()))
    prev = vals
    if "Back to state" in block:
        print("   ... loops back:", re.search(r"Back to state[^\n]*", block).group(0))
