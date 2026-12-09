"""Do the Python properties say what the TLA+ properties say?

    python3 Tasks/LoyaltyPoints/check_properties.py [-n N] [--only NAME ...] [extra traces ...]

properties.py restates each TLA+ property of LoyaltyPoints.tla in Python, for
developers. This checks every restatement against the original on a corpus
of real runs: TLC evaluates the TLA+ property on each run (trace validation
with the property as an extra invariant), Python evaluates its version, and
the two verdicts must be equal on every run.


The corpus: N sampled runs of the code (default 30), plus any extra trace
files given, such as replayed TLC counterexamples: runs that break the
properties. Healthy code breaks none, so a property no run breaks is
reported as untested: the corpus cannot tell a correct restatement from
`return []`. Give it the runs of a change that breaks the property.

Exits 0 if every property agrees with TLC on every run.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "lib" / "tla"))
sys.path.insert(0, str(HERE / "python"))
from check_traces import check  # noqa: E402
from properties import KIND, PROPERTIES  # noqa: E402

SPEC = HERE / "tla" / "LoyaltyPointsTrace.tla"


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("-n", type=int, default=30, help="sampled runs of the code")
    p.add_argument("--only", nargs="*", help="TLA+ property names")
    p.add_argument("extra", type=Path, nargs="*", help="more trace files")
    args = p.parse_args()
    # Liveness is not checked here: trace validation evaluates invariants on
    # a run's states, and a run's states alone do not make a fair cycle.
    names = [n for n in PROPERTIES if (not args.only or n in args.only) and KIND[n] == "INVARIANT"]

    gen = HERE / "python" / "generated"
    files = list(args.extra)
    out = gen / "corpus"
    subprocess.run(
        ["uv", "run", "python/gen_traces.py", "-n", str(args.n), "--show", "0", "--seed", "1", "--out", str(out)],
        cwd=HERE, check=True, stdout=subprocess.DEVNULL, env={**os.environ, "VIRTUAL_ENV": ""},
    )
    files += sorted(out.glob("*.json"))

    # One TLC run per (run, property): TLC reports only the first invariant a
    # state breaks, so checking them together hides all but one.
    def judge(job):
        f, name = job
        return f, name, check(SPEC, f.resolve(), {}, (name,))

    jobs = [(f, n) for f in files for n in names]
    with ThreadPoolExecutor(max(1, (os.cpu_count() or 2) // 2)) as pool:
        results = list(pool.map(judge, jobs))

    ok = True
    for f, name, r in results:
        if r.verdict != "accepted":
            ok = False
            print(f"cannot judge {f} for {name}: model {r.verdict}: {r.detail}")
    tlc_broken = {(f, n) for f, n, r in results if r.verdict == "accepted" and n in r.violated}
    judged = sorted({f for f, _, r in results if r.verdict == "accepted"})

    print(f"{'property':<20} {'runs':>5} {'broken (TLC)':>13} {'disagree':>9}   result")
    for name in names:
        broken = disagree = 0
        examples = []
        for f in judged:
            tlc = (f, name) in tlc_broken
            py = bool(PROPERTIES[name](json.loads(f.read_text())))
            broken += tlc
            if tlc != py:
                disagree += 1
                examples.append(f"    {f.parent.name}/{f.name}: TLC says {'broken' if tlc else 'holds'}, "
                                f"Python says {'broken' if py else 'holds'}")
        verdict = "DISAGREES" if disagree else "agrees" if broken else "untested: no run breaks it"
        ok &= not disagree
        print(f"{name:<20} {len(judged):>5} {broken:>13} {disagree:>9}   {verdict}")
        for e in examples[:3]:
            print(e)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
