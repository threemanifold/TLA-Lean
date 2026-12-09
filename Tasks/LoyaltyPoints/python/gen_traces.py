"""Sample runs of loyalty.py with Hypothesis and save them as traces.

    uv run Tasks/LoyaltyPoints/python/gen_traces.py [-n N] [--seed S] [--out DIR]

Each distinct run of the code (loyalty.py) becomes DIR/trace-NNN.json, for
checking against LoyaltyPoints.tla. The same seed gives the same traces. Prints how many traces contain each feature
(crash, redelivery, ...), how many break a property in Python (properties.py), and
which fault positions the traces cover (see sim.coverage).
"""

from __future__ import annotations

import argparse
import json
import shutil
from collections import Counter
from pathlib import Path

from hypothesis import HealthCheck, Phase, given, seed, settings
from properties import PROPERTIES, violations
from sim import features, format_coverage, format_trace, traces

HERE = Path(__file__).resolve().parent


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("-n", type=int, default=50, help="examples Hypothesis generates")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--out", type=Path, default=HERE / "generated" / "traces")
    p.add_argument("--show", type=int, default=1, help="traces to print")
    args = p.parse_args()

    found: dict[str, dict] = {}  # Hypothesis may repeat a run; keep one of each

    @seed(args.seed)
    @settings(
        max_examples=args.n,
        phases=[Phase.generate],  # no shrinking: we keep runs, we do not hunt bugs here
        database=None,
        deadline=None,
        suppress_health_check=list(HealthCheck),
    )
    @given(traces())
    def collect(trace: dict) -> None:
        found.setdefault(json.dumps(trace, sort_keys=True), trace)

    collect()

    shutil.rmtree(args.out, ignore_errors=True)
    args.out.mkdir(parents=True)
    runs = list(found.values())
    for i, trace in enumerate(runs, 1):
        (args.out / f"trace-{i:03}.json").write_text(json.dumps(trace, indent=1) + "\n")

    counts = Counter(f for t in runs for f in features(t))
    broken = Counter(v.split(":")[0] for t in runs for v in violations(t))
    steps = [len(t["steps"]) for t in runs]
    print(f"{len(runs)} distinct traces of the code in {args.out}")
    print(f"steps per trace: min {min(steps)}, max {max(steps)}, mean {sum(steps) / len(steps):.1f}")
    print("traces containing:")
    for f in ["redelivery", "overlapping attempts", "crash", "timeout", "dropped",
              "balance too high", "balance too low", "unknown call"]:
        print(f"  {f:<22} {counts[f]:>4}")
    print("traces breaking, checked in Python:")
    for inv in PROPERTIES:
        print(f"  {inv:<22} {broken[inv]:>4}")
    print(format_coverage(runs))
    # Show the most telling runs: invariant breakers first, then busy ones, then short ones.
    telling = sorted(runs, key=lambda t: (not violations(t), -len(features(t)), len(t["steps"])))
    for t in telling[: args.show]:
        print("\nexample:\n" + format_trace(t))


if __name__ == "__main__":
    main()
