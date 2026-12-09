"""Plant bugs in the model and see whether trace validation catches them.

    python3 Tasks/LoyaltyPoints/mutants.py [-n N] [--only NAME ...]

Each mutant is one textual change to LoyaltyPoints.tla or Eventarc.tla. The
runner copies both specs (and the trace spec) to generated/mutants/<name>/,
applies the change there, and checks traces of the code against the copy. The real specs are never touched.

Trace validation can only reject a model that forbids or changes something
the code does (too strict, or wrong). A model that merely allows more than
the code does (too loose) accepts every real trace. So each mutant says what
we expect:
  caught   some trace must be rejected
  slips    every trace must be accepted: a known blind spot, which only
           the other direction (TLC traces replayed in Python) can catch

Traces: N of the code (default 50), from python/gen_traces.py.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "lib" / "tla"))
from check_traces import check  # noqa: E402

TASK_SPEC = HERE / "tla" / "LoyaltyPoints.tla"
LIB_SPEC = ROOT / "lib" / "tla" / "Eventarc.tla"


@dataclass
class Mutant:
    name: str
    file: str  # "LoyaltyPoints" or "Eventarc"
    old: str  # must occur exactly once
    new: str
    expect: str  # caught | slips
    what: str


MUTANTS = [
    Mutant("none", "LoyaltyPoints", "", "", "slips", "no change: the positive control"),
    # -- handler model wrong: should be caught -----------------------------------------
    Mutant(
        "txn-off-by-one", "LoyaltyPoints",
        "balance' = balance + Points", "balance' = balance + Points + 1", "caught",
        "the transaction adds one point too many",
    ),
    Mutant(
        "txn-no-check", "LoyaltyPoints",
        '/\\ IF status[OrderOf(a)] = "PAID"', "/\\ IF TRUE", "caught",
        "the transaction credits even an order already rewarded",
    ),
    Mutant(
        "txn-no-mark", "LoyaltyPoints",
        """/\\ status' = [status EXCEPT ![OrderOf(a)] = "REWARDED"]\n       ELSE""",
        """/\\ UNCHANGED status\n       ELSE""", "caught",
        "the transaction credits but does not mark the order",
    ),
    # -- environment model wrong: should be caught -------------------------------------
    Mutant(
        "no-crash-after-commit", "Eventarc",
        "Crash(a) ==\n  /\\ crashes < MaxCrashes",
        'Crash(a) ==\n  /\\ crashes < MaxCrashes\n  /\\ attempts[a].pc # "return"', "caught",
        "the worker never dies between its transaction and its answer: the "
        "model would hide the redelivery of an event already credited",
    ),
    Mutant(
        "zombie-answer-acks", "Eventarc",
        'IF @ = "zombie" THEN "late"', 'IF @ = "zombie" THEN "acked"', "caught",
        "a timed-out attempt's answer still counts as an ack",
    ),
    # -- model too loose: should slip through ------------------------------------------
    Mutant(
        "unbounded-crashes", "Eventarc",
        "Crash(a) ==\n  /\\ crashes < MaxCrashes\n", "Crash(a) ==\n", "slips",
        "crashes ignore MaxCrashes: more crashes allowed than the code ever sees",
    ),
    Mutant(
        "always-duplicates", "Eventarc",
        "\\/ Duplicates                         \\* spurious redelivery",
        "\\/ TRUE                               \\* spurious redelivery", "slips",
        "redelivery while running or after ack, even with Duplicates = FALSE",
    ),
]


def build(m: Mutant) -> Path:
    """Copy the specs to generated/mutants/<name>/ and apply the mutant there.
    TLC finds modules in the spec's own folder before the library path, so
    the copied Eventarc.tla wins over lib/tla/Eventarc.tla."""
    d = HERE / "tla" / "generated" / "mutants" / m.name
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    for src in [TASK_SPEC, LIB_SPEC, HERE / "tla" / "LoyaltyPointsTrace.tla"]:
        shutil.copy(src, d / src.name)
    if m.old:
        target = d / f"{m.file}.tla"
        text = target.read_text()
        assert text.count(m.old) == 1, f"{m.name}: {m.old!r} occurs {text.count(m.old)} times in {m.file}.tla"
        target.write_text(text.replace(m.old, m.new))
    return d / "LoyaltyPointsTrace.tla"


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("-n", type=int, default=50, help="traces of the code")
    p.add_argument("--only", nargs="*", help="mutant names")
    args = p.parse_args()
    mutants = [m for m in MUTANTS if not args.only or m.name in args.only]

    out = HERE / "python" / "generated" / "traces-mutants"
    subprocess.run(
        ["uv", "run", "python/gen_traces.py", "-n", str(args.n), "--show", "0", "--out", str(out)],
        cwd=HERE, check=True, stdout=subprocess.DEVNULL, env={**os.environ, "VIRTUAL_ENV": ""},
    )
    traces = sorted(out.glob("*.json"))

    print(f"{'mutant':<22} {'expect':<7} {'rejected':>12}   result")
    ok_all = True
    examples = []
    with ThreadPoolExecutor(max(1, (os.cpu_count() or 2) // 2)) as pool:
        for m in mutants:
            spec = build(m)
            results = list(pool.map(lambda f: check(spec, f, {}), traces))
            errors = [r for r in results if r.verdict == "error"]
            rejected = [r for r in results if r.verdict == "rejected"]
            ok = not errors and (bool(rejected) == (m.expect == "caught"))
            ok_all &= ok
            mark = "as expected" if ok else ("ERRORS" if errors else "UNEXPECTED")
            print(f"{m.name:<22} {m.expect:<7} {len(rejected):>5}/{len(traces):<6}   {mark}")
            if rejected:
                examples.append((m, min(rejected, key=lambda r: r.steps)))  # the shortest
            if errors:
                print(f"    {len(errors)} errors, e.g. {errors[0].detail}")

    for m, r in examples:
        print(f"\n{m.name}: {m.what}\n  {r.name}: " + r.detail.replace("\n", "\n  "))
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
