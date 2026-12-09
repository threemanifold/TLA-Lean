"""Run loyalty.py under the Eventarc harness and record what happens.

One run: a fresh store, a Config (the TLA constants), and a sequence of
moves (deliver, step, crash, timeout) chosen by Hypothesis. After every move
the trace records the TLA action it was and the state both sides share:

    balance    users/u1.balance                     TLA: balance
    status     orders/<o>.status                    TLA: status
    attempts   [event, status] per attempt          TLA: attempts (without pc)
    crashes    crashes so far                       TLA: crashes

Not recorded: the model's pc and credits. The code has no such
variables; TLC works them out when it checks the trace.

The labels below map each store call to the action of LoyaltyPoints.tla it
corresponds to (HandlerStep there looks the action up by its label). A call
with no label becomes "Unknown(...)", which no TLA action matches, so trace
validation flags it. When the handler makes a new kind of store call, it
gets a label here and an action in the model.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib" / "python"))

from eventarc import Config, Eventarc, Move, PausingStore  # noqa: E402
from hypothesis import event as note  # noqa: E402
from hypothesis import strategies as st  # noqa: E402
import loyalty  # noqa: E402
from loyalty import PAID, OrderPaid, order_path, user_path  # noqa: E402
from store import Store  # noqa: E402

ORDERS = ("o1", "o2")
USER = "u1"
POINTS = 1

# (op, collection) -> TLA action in LoyaltyPoints.tla
ACTIONS = {
    ("transaction", None): "Txn",
}


def label(op: str, path: str | None) -> str:
    collection = path.split("/")[0] if path else None
    return ACTIONS.get((op, collection), f"Unknown({op} {path})")


def fresh_store(orders: tuple[str, ...]) -> Store:
    store = Store()
    store.set(user_path(USER), {"balance": 0})
    for o in orders:
        store.set(order_path(o), {"user_id": USER, "points": POINTS, "status": PAID})
    return store


def observe(store: Store, arc: Eventarc) -> dict[str, Any]:
    return {
        "balance": store.get(user_path(USER))["balance"],
        "status": {o: store.get(order_path(o))["status"] for o in arc.config.events},
        "attempts": [[x.event, x.status] for x in arc.attempts],
        "crashes": arc.crashes,
    }


MAX_STEPS = 80  # with RetryForever a run need not end; this cuts it


def run(
    config: Config,
    choose: Callable[[list[Move]], Move | None],
    after_step: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """One run of the handler (loyalty.handle_order_paid). Until no move is
    enabled (TLA: Quiescent), until choose returns None (a replayed schedule
    that ends earlier), or for MAX_STEPS steps. after_step sees each step as
    it is recorded."""
    store = fresh_store(config.events)
    def attempt(event: str, pause: Callable[[str], None]) -> None:
        loyalty.handle_order_paid(PausingStore(store, pause, label), OrderPaid(event))

    arc = Eventarc(config, attempt, deliver_action="Receive")
    trace: dict[str, Any] = {
        # Orders are there before the run (Placing "given"): the harness runs the handler alone.
        "constants": {**config.constants(), "Points": POINTS, "Placing": "given", "MaxOrderCrashes": 0},
        "init": observe(store, arc),
        "steps": [],
    }
    try:
        while (moves := arc.enabled()) and len(trace["steps"]) < MAX_STEPS:
            move = choose(moves)
            if move is None:
                break
            # Where things stand, for coverage: the step a faulted attempt was
            # about to take, or the steps other attempts of a redelivered event
            # are about to take.
            if move[0] in ("crash", "timeout"):
                where = {"at": arc.attempt(move[1]).next_action}
            elif move[0] == "deliver":
                where = {"during": [x.next_action for x in arc.attempts_of(move[1])
                                    if x.status in ("running", "zombie")]}
            else:
                where = {}
            action, a = arc.apply(move)
            # move and enabled: for liveness, to tell a fair cycle (properties.py)
            step = {"action": action, "attempt": a, **where, "move": list(move), "enabled": [list(m) for m in moves]}
            if move[0] == "deliver":
                step["event"] = move[1]
            trace["steps"].append({**step, "state": observe(store, arc)})
            if after_step:
                after_step(trace["steps"][-1])
        trace["quiescent"] = not arc.enabled()  # at rest: the Settled properties apply
        trace["dropped"] = [e for e in config.events if arc.dropped(e)]
    finally:
        arc.close()
    return trace


# -- Hypothesis ----------------------------------------------------------------

configs = st.builds(
    Config,
    events=st.just(ORDERS),
    max_deliveries=st.integers(1, 3),
    max_crashes=st.integers(0, 2),
    duplicates=st.booleans(),
    zombies=st.booleans(),
    retry_forever=st.booleans(),
)


@st.composite
def traces(draw: st.DrawFn) -> dict[str, Any]:
    config = draw(configs)
    trace = run(config, lambda moves: draw(st.sampled_from(moves)))
    for feature in features(trace):
        note(feature)
    return trace


# -- what a trace contains, for coverage -----------------------------------------


def features(trace: dict[str, Any]) -> list[str]:
    """The interesting things that happened in a trace."""
    steps = trace["steps"]
    actions = [s["action"] for s in steps]
    found = []
    if "Crash" in actions:
        found.append("crash")
    if "Timeout" in actions:
        found.append("timeout")
    if any(a.startswith("Unknown") for a in actions):
        found.append("unknown call")
    if trace["dropped"]:
        found.append("dropped")
    redelivered = overlap = False
    for i, s in enumerate(steps):
        if s["action"] != "Receive":
            continue
        before = steps[i - 1]["state"]["attempts"] if i else []
        same = [status for ev, status in before if ev == s["event"]]
        redelivered |= bool(same)
        overlap |= any(status in ("running", "zombie") for status in same)
    if redelivered:
        found.append("redelivery")
    if overlap:
        found.append("overlapping attempts")
    end = steps[-1]["state"] if steps else trace["init"]
    rewarded = sum(v == "REWARDED" for v in end["status"].values())
    if end["balance"] > POINTS * rewarded:
        found.append("balance too high")
    if end["balance"] < POINTS * rewarded:
        found.append("balance too low")
    return found


HANDLER_STEPS = [*ACTIONS.values(), "Return", "Raise"]  # in handler order
FAULTS = ["crash", "timeout", "redelivery"]


def coverage(traces: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """For each handler step and each fault: how many traces have that fault
    strike right before that step. "redelivery": the event is delivered
    again while another attempt of it is about to take the step.

    These are the schedules that tell models apart: a model wrong about what
    happens when a worker dies between Credit and Mark is only caught by a
    trace with a crash right before Mark."""
    steps = [a for a in HANDLER_STEPS if any(s["action"] == a for t in traces for s in t["steps"])]
    table = {a: {f: 0 for f in FAULTS} for a in steps}
    for t in traces:
        hit = set()
        for s in t["steps"]:
            if s["action"] in ("Crash", "Timeout"):
                hit.add((s["at"], s["action"].lower()))
            elif s["action"] == "Receive":
                hit.update((at, "redelivery") for at in s["during"])
        for at, fault in hit:
            if at in table:
                table[at][fault] += 1
    return table


def format_coverage(traces: list[dict[str, Any]]) -> str:
    table = coverage(traces)
    lines = ["coverage: traces with a fault right before each handler step (! = none)",
             f"  {'before':<12}" + "".join(f"{f:>12}" for f in FAULTS)]
    for step, row in table.items():
        cells = "".join(f"{(str(n) if n else '0 !'):>12}" for n in row.values())
        lines.append(f"  {step:<12}{cells}")
    return "\n".join(lines)


def format_trace(trace: dict[str, Any]) -> str:
    c = trace["constants"]
    head = (
        f"MaxDeliveries={c['MaxDeliveries']} MaxCrashes={c['MaxCrashes']} "
        f"Duplicates={c['Duplicates']} Zombies={c['Zombies']} RetryForever={c['RetryForever']}"
    )

    def state(s: dict[str, Any]) -> str:
        orders = " ".join(f"{o}={v}" for o, v in s["status"].items())
        atts = " ".join(f"{i}:{ev}:{st}" for i, (ev, st) in enumerate(s["attempts"], 1))
        return f"balance={s['balance']} {orders}  [{atts}]"

    lines = [head, f"  0  {'init':<14} {state(trace['init'])}"]
    for i, s in enumerate(trace["steps"], 1):
        what = f"{s['action']}({s['attempt']})" + (f" {s['event']}" if "event" in s else "")
        lines.append(f"{i:>3}  {what:<14} {state(s['state'])}")
    return "\n".join(lines)
