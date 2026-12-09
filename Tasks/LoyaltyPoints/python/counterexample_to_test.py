"""Turn a TLC counterexample into a plain pytest test.

    uv run Tasks/LoyaltyPoints/python/counterexample_to_test.py <tla/generated/X.out> [--out DIR]

X.out is TLC's output for a violated invariant or liveness property; X.cfg
next to it says which constants it was found with (lib/tla/tlc.sh writes
both). Steps:

  1. read the trace and turn it into harness moves (eventarc.moves_from_states).
     A liveness counterexample may be a loop ("Back to state N"): the moves
     then go round it once more, up to a state with no attempt mid-handler,
     so the replay ends in a state it had before (properties.cycle);
  2. replay the moves on the real code, comparing the code's state with
     TLC's after every move. Any
     difference means the model deviates from the code: no test is written;
  3. evaluate the property's Python version (properties.py) on the replay.
     It must fail too; if it holds, the Python version disagrees with TLA+:
     no test is written;
  4. write counterexamples/test_<property>_<id>.py: the schedule as readable
     moves, the property as the assertion. It fails until the code is fixed.
     Next to it, test_<property>_<id>.json holds the same counterexample as data.

Exits 0 if a test was written, 1 if a check failed, 2 if the input cannot be
used (no counterexample, a property with no Python version yet, a loop with
an attempt mid-handler throughout).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "lib" / "tla"))
sys.path.insert(0, str(HERE.parents[2] / "lib" / "python"))

from eventarc import moves_from_states  # noqa: E402
from properties import ACTIVE, PROPERTIES, cycle  # noqa: E402
from replay import Config, ScheduleDoesNotApply, Scheduled, run_schedule  # noqa: E402
from sim import POINTS  # noqa: E402
from tlc_trace import parse_cfg, parse_trace  # noqa: E402


def snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def model_view(vars: dict[str, Any]) -> dict[str, Any]:
    """TLC's state, in the shape sim.observe gives the code's."""
    return {
        "balance": vars["balance"],
        "status": dict(vars["status"]),
        "attempts": [[x["event"], x["status"]] for x in vars["attempts"]],
        "crashes": vars["crashes"],
    }


def comment(step: dict[str, Any], before: dict[str, Any]) -> str:
    """What a move did, in words, for the test's comments."""
    after = step["state"]
    a = step["attempt"]
    if step["action"] == "Receive":
        if len(after["attempts"]) == len(before["attempts"]):
            return f"redelivered: a new attempt {a}, in the slot of the failed one"
        return f"attempt {a}"
    if step["action"] == "Crash":
        return f"attempt {a} dies before its {step['at']}"
    if step["action"] == "Timeout":
        return f"attempt {a} times out before its {step['at']}, and keeps running"
    notes = []
    if after["balance"] != before["balance"]:
        notes.append(f"balance {before['balance']} -> {after['balance']}")
    notes += [f"{o} {v}" for o, v in after["status"].items() if before["status"][o] != v]
    status = after["attempts"][a - 1][1]
    if status != before["attempts"][a - 1][1]:
        notes.append(f"attempt {a} {status}")
    return ", ".join(notes)


def tla_text(v: Any) -> str:
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, list):
        return "{" + ",".join(map(str, v)) + "}"
    return str(v)


def render(prop: str, out_file: Path, consts: dict[str, Any], config: Config,
           schedule: list[Scheduled], trace: dict[str, Any], loop: tuple[int, int] | None) -> str:
    used = sorted({s.move[0] for s in schedule})
    lines, before = [], trace["init"]
    for k, (s, taken) in enumerate(zip(schedule, trace["steps"])):
        if loop and k == loop[0]:
            lines.append(f"        # the loop: the moves below bring back the state after move {loop[0]}, "
                         "so they can repeat forever")
        note = comment(taken, before)
        lines.append((f"        {str(s) + ',':<26}" + (f"# {note}" if note else "")).rstrip())
        before = taken["state"]
    cs = " ".join(f"{k}={tla_text(v)}" for k, v in consts.items())
    events = ", ".join(json.dumps(e) for e in config.events) + ("," if len(config.events) == 1 else "")
    config_src = (f"Config(events=({events}), max_deliveries={config.max_deliveries}, "
                  f"max_crashes={config.max_crashes}, duplicates={config.duplicates}, zombies={config.zombies}"
                  + (", retry_forever=True)" if config.retry_forever else ")"))
    return f'''"""TLC counterexample to {prop}, as a test.

TLC found it in tla/LoyaltyPoints.tla with
  {cs}
The replay below matched TLC's state after every move.{LOOP_NOTE if loop else ""}

Is this test valid? Check that Eventarc can really do this (the moves),
and that {prop} should hold afterwards. If so, fix the handler
until the test passes. If the handler changes so much that the schedule
no longer fits, the test is skipped: the counterexample is outdated, not
fixed.

Generated by counterexample_to_test.py.
"""

from properties import {snake(prop)}
from replay import Config, replay, {", ".join(used)}

CONFIG = {config_src}


def test_{snake(prop)}():
    trace = replay(CONFIG, [
{chr(10).join(lines)}
    ])
    broken = {snake(prop)}(trace)
    assert not broken, "; ".join(broken)
'''


LOOP_NOTE = """
TLC's counterexample is a loop: a run that goes round forever without the
property's good thing happening. The replay goes round it once more, until
the state repeats exactly; from there it could repeat forever."""


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path, help="TLC output with a counterexample (X.out, with X.cfg next to it)")
    p.add_argument("--out-dir", type=Path, default=HERE / "counterexamples")
    args = p.parse_args()

    out = args.out.read_text()
    consts, names = parse_cfg(args.out.with_suffix(".cfg").read_text())
    m = re.search(r"Invariant (\w+) is violated", out)
    if m:
        prop, kind = m.group(1), "INVARIANT"
    elif "Temporal properties were violated" in out:
        prop, kind = [n for n in names if n != "TypeOK"][-1], "PROPERTY"
    else:
        print(f"cannot use {args.out}: no violation in it")
        return 2
    if prop not in PROPERTIES:
        print(f"{prop} has no Python version yet: add one to properties.py, check it with "
              "check_properties.py, then run this again")
        return 2
    if consts.get("Placing", "given") != "given":
        print(f"the counterexample involves the Orders service (Placing={consts['Placing']}), which the "
              "harness does not run: it replays the handler alone. A test for it needs the services "
              "(python/services): the integration tier")
        return 2
    if consts["Points"] != POINTS:
        print(f"the harness gives every order {POINTS} point(s), the counterexample uses Points={consts['Points']}")
        return 2

    states, back = parse_trace(out)
    seq = [(s.action, s.vars) for s in states]
    if back is not None:
        # Round the loop once more, up to its first state with no attempt
        # mid-handler: there the code's recorded state is its whole state, so
        # the replay can show it repeats (properties.cycle).
        closing = re.search(r"Back to state \d+: <(\w+)", out).group(1)
        loop = states[back - 1:]
        idle = [k for k, s in enumerate(loop) if not any(x["status"] in ACTIVE for x in s.vars["attempts"])]
        if not idle:
            print("cannot replay this loop as a test: in every state of it some attempt is mid-handler, "
                  "and the trace does not record a handler's local variables")
            return 2
        seq += [(closing, loop[0].vars)] + [(s.action, s.vars) for s in loop[1:idle[0] + 1]]
    moves = moves_from_states(seq)
    expected = [model_view(vars) for (_, vars), mv in zip(seq[1:], moves) if mv]
    schedule = [Scheduled(mv, label if mv[0] == "step" else None) for mv, label in filter(None, moves)]
    config = Config(
        events=tuple(consts["Events"]), max_deliveries=consts["MaxDeliveries"], max_crashes=consts["MaxCrashes"],
        duplicates=consts["Duplicates"], zombies=consts["Zombies"], retry_forever=consts.get("RetryForever", False),
    )

    # 2. The code must do what TLC says, step by step.
    try:
        trace = run_schedule(config, schedule)
    except ScheduleDoesNotApply as e:
        print(f"model deviates from the code: {e}")
        return 1
    for i, (taken, want) in enumerate(zip(trace["steps"], expected), 1):
        if taken["state"] != want:
            print(f"model deviates from the code at move {i} ({schedule[i - 1]}):\n"
                  f"  TLC:  {json.dumps(want)}\n  code: {json.dumps(taken['state'])}")
            return 1

    # 3. The Python version of the property must see the violation too.
    found = PROPERTIES[prop](trace)
    if not found:
        print(f"TLC says {prop} is violated, but its Python version holds on the replay: "
              "properties.py disagrees with the TLA+ property")
        return 1

    # 4. Write the test.
    key = json.dumps([repr(config), [str(s) for s in schedule]])
    target = args.out_dir / f"test_{snake(prop)}_{hashlib.sha1(key.encode()).hexdigest()[:6]}.py"
    target.parent.mkdir(parents=True, exist_ok=True)
    loop = cycle(trace) if back is not None else None
    target.write_text(render(prop, args.out, consts, config, schedule, trace, loop))
    # The same counterexample as data, for tools that build on it (conventional_test.py).
    target.with_suffix(".json").write_text(json.dumps({
        "property": prop, "kind": kind, "constants": consts, "tlc_out": str(args.out),
        "loop": list(loop) if loop else None,
        "schedule": [{"move": list(s.move), "label": s.label} for s in schedule],
        "trace": trace,
    }, indent=1) + "\n")
    print(f"wrote {target} (and {target.with_suffix('.json').name})")
    print(f"  {len(schedule)} moves; the replay matched TLC at every move; Python says: {'; '.join(found)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
