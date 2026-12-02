"""Event sourcing. Mimics production code.

An event is a timestamp plus a partial record (the fields it sets).
A store appends every event to an immutable log and keeps a live state
that is updated by applying the event.

Two stores, fed the same deliveries:
  Store     baseline. Overwrites mentioned fields in arrival order. Correct
            only if the environment delivers in timestamp order.
  LWWStore  feature 1. Keeps a timestamp per field and accepts a value only
            if it is newer (last-writer-wins). Correct in any arrival order.

Keep `apply` and `apply_lww` structurally identical to their TLA+ and Lean copies.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

Field = str
Value = int

# The live record: field -> value.
State = dict[Field, Value]


@dataclass(frozen=True)
class Event:
    ts: int
    fields: Mapping[Field, Value]


def apply(state: State, event: Event) -> State:
    """Overwrite the fields the event mentions, leave the rest. Pure."""
    return {**state, **event.fields}


def replay(log: list[Event]) -> State:
    """The state is, by definition, the fold of apply over the log."""
    state: State = {}
    for e in log:
        state = apply(state, e)
    return state


@dataclass
class Store:
    log: list[Event] = field(default_factory=list)
    state: State = field(default_factory=dict)

    def receive(self, event: Event) -> None:
        """One delivery. Append-only log, live state updated in step."""
        self.log.append(event)
        self.state = apply(self.state, event)


# ---------------------------------------------------------------------------
# Feature 1: per-field last-writer-wins.


@dataclass(frozen=True)
class Stamped:
    val: Value
    ts: int


# The LWW record: field -> (value, timestamp it came from).
LWWState = dict[Field, Stamped]


def apply_lww(state: LWWState, event: Event) -> LWWState:
    """Per field, accept the event's value only if its timestamp is newer. Pure."""
    new = dict(state)
    for f, v in event.fields.items():
        if f not in state or event.ts > state[f].ts:
            new[f] = Stamped(v, event.ts)
    return new


def replay_lww(log: list[Event]) -> LWWState:
    state: LWWState = {}
    for e in log:
        state = apply_lww(state, e)
    return state


@dataclass
class LWWStore:
    log: list[Event] = field(default_factory=list)
    state: LWWState = field(default_factory=dict)

    def receive(self, event: Event) -> None:
        self.log.append(event)
        self.state = apply_lww(self.state, event)

    def values(self) -> State:
        """The record as a client sees it, timestamps stripped."""
        return {f: s.val for f, s in self.state.items()}
