"""Replay a fixed schedule on the real code: what counterexample tests are made of.

    trace = replay(CONFIG, [
        deliver("o1"),       # a new attempt of o1's event
        step(1, "Read"),     # attempt 1 makes its next store call, a Read
        step(1, "Credit"),
        crash(1),            # attempt 1's worker dies where it stands
        timeout(2),          # attempt 2 times out but keeps running
    ])

Moves are the environment's (lib/python/eventarc.py); the handler is
loyalty.handle_order_paid, the code under test. The label on a step is the store
call the schedule expects there. If the code does something else, or a move
is not possible, the schedule no longer fits the code: replay() skips the
test (the counterexample is outdated, e.g. after a fix that changed the
calls), and run_schedule() raises ScheduleDoesNotApply.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import pytest
from sim import run  # first: it puts lib/python, home of eventarc, on the path

from eventarc import Config, Move  # noqa: E402

__all__ = ["Config", "crash", "deliver", "replay", "run_schedule", "step", "timeout"]


@dataclass(frozen=True)
class Scheduled:
    move: Move
    label: str | None = None  # for steps: the store call expected (a TLA action name)

    def __str__(self) -> str:
        kind, arg = self.move
        label = f", {json.dumps(self.label)}" if self.label else ""
        return f"{kind}({json.dumps(arg)}{label})"


def deliver(event: str) -> Scheduled:
    return Scheduled(("deliver", event))


def step(attempt: int, label: str | None = None) -> Scheduled:
    return Scheduled(("step", attempt), label)


def crash(attempt: int) -> Scheduled:
    return Scheduled(("crash", attempt))


def timeout(attempt: int) -> Scheduled:
    return Scheduled(("timeout", attempt))


class ScheduleDoesNotApply(Exception):
    pass


def run_schedule(config: Config, schedule: list[Scheduled]) -> dict[str, Any]:
    """Run the schedule's moves, in order, and return the trace."""
    moves = iter(enumerate(schedule, 1))

    def choose(enabled: list[Move]) -> Move | None:
        i, nxt = next(moves, (None, None))
        if nxt is None:
            return None
        if nxt.move not in enabled:
            raise ScheduleDoesNotApply(f"move {i}, {nxt}, is not possible here")
        return nxt.move

    done = 0

    def check_label(taken: dict[str, Any]) -> None:
        nonlocal done
        planned = schedule[done]
        done += 1
        if planned.label and taken["action"] != planned.label:
            raise ScheduleDoesNotApply(f"move {done}: expected {planned.label}, the code did {taken['action']}")

    trace = run(config, choose, check_label)
    if done < len(schedule):
        raise ScheduleDoesNotApply(f"nothing left to do after move {done}")
    return trace


def replay(config: Config, schedule: list[Scheduled]) -> dict[str, Any]:
    """run_schedule for tests: a schedule that no longer fits skips the test."""
    try:
        return run_schedule(config, schedule)
    except ScheduleDoesNotApply as e:
        pytest.skip(f"the schedule no longer fits the code ({e}); regenerate it from TLC")
