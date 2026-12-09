"""Eventarc delivery, as a Python test harness. Mirrors lib/tla/Eventarc.tla.

The harness plays the environment: it decides when an event is delivered,
which attempt takes its next step, and when an attempt crashes or times out.
It never decides what a step does. Each attempt runs the real handler in its
own thread, and that thread pauses before every store call until the harness
lets it go. Only one thread runs at a time, so a run is a deterministic
function of the moves chosen.

A move is one of
    ("deliver", e)   a new attempt of event e        TLA: Deliver(e, ...)
    ("step", a)      attempt a does its next call    TLA: the handler action
                     and runs up to the one after    the call is labelled with
    ("crash", a)     attempt a dies where it is      TLA: Crash(a)
    ("timeout", a)   attempt a becomes a zombie      TLA: Timeout(a)

The guards in `enabled` copy the TLA ones (CanDeliver, Active, ...). Keep the
two files in step: this copy is the part of the environment that trace
validation cannot check, since both sides assume the same thing.

Step size: a step is one store call (a whole transaction counts as one), or
the final response. `PausingStore` puts the pauses in; the label it gives a
call is the name of the TLA action that call corresponds to.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

Move = tuple[str, Any]
Pause = Callable[[str], None]

RUNNING, ZOMBIE, ACKED, FAILED, LATE, DEAD = "running", "zombie", "acked", "failed", "late", "dead"


@dataclass(frozen=True)
class Config:
    """The TLA constants of Eventarc.tla, for one run."""

    events: tuple[str, ...]
    max_deliveries: int
    max_crashes: int
    duplicates: bool
    zombies: bool
    retry_forever: bool = False

    def constants(self) -> dict[str, Any]:
        return {
            "Events": list(self.events),
            "MaxDeliveries": self.max_deliveries,
            "MaxCrashes": self.max_crashes,
            "Duplicates": self.duplicates,
            "Zombies": self.zombies,
            "RetryForever": self.retry_forever,
        }


class Killed(BaseException):
    """Raised in a crashed attempt's thread, at the pause where it was parked."""


class Attempt:
    def __init__(self, id: int, event: str) -> None:
        self.id = id
        self.event = event
        self.status = RUNNING
        self.next_action: str | None = None  # the step it is parked before; None once its thread ended
        self.ok: bool | None = None  # how the handler ended: returned (True) or raised (False)
        self.error: BaseException | None = None
        self._go = threading.Semaphore(0)
        self._parked = threading.Semaphore(0)
        self._kill = False
        self._thread: threading.Thread | None = None

    # -- in the attempt's thread ---------------------------------------------

    def pause(self, action: str) -> None:
        self.next_action = action
        self._parked.release()
        self._go.acquire()
        if self._kill:
            raise Killed

    def _main(self, run: Callable[[str, Pause], None], respond: str, raised: str) -> None:
        try:
            try:
                run(self.event, self.pause)
                self.ok = True
            except Exception as e:  # an error response; Killed is not an Exception
                self.ok, self.error = False, e
            self.pause(respond if self.ok else raised)
        except Killed:
            pass
        self.next_action = None
        self._parked.release()

    # -- in the harness ------------------------------------------------------

    def start(self, run: Callable[[str, Pause], None], respond: str, raised: str) -> None:
        self._thread = threading.Thread(target=self._main, args=(run, respond, raised), daemon=True)
        self._thread.start()
        self._parked.acquire()  # wait until it reaches its first pause

    def resume(self, kill: bool = False) -> None:
        self._kill = kill
        self._go.release()
        self._parked.acquire()  # wait until it reaches its next pause, or ends
        if self.next_action is None and self._thread is not None:
            self._thread.join()


class Eventarc:
    """The environment. `run(event, pause)` runs the handler for one attempt."""

    def __init__(
        self,
        config: Config,
        run: Callable[[str, Pause], None],
        deliver_action: str = "Deliver",
        respond_action: str = "Return",
        raise_action: str = "Raise",
    ) -> None:
        self.config = config
        self._run = run
        self._deliver_action = deliver_action
        self._respond_action = respond_action
        self._raise_action = raise_action
        self.attempts: list[Attempt] = []  # attempt a is attempts[a - 1], as in TLA
        self.crashes = 0

    # -- the TLA definitions -------------------------------------------------

    def attempt(self, a: int) -> Attempt:
        return self.attempts[a - 1]

    def attempts_of(self, e: str) -> list[Attempt]:
        return [x for x in self.attempts if x.event == e]

    def deliveries(self, e: str) -> int:
        return len(self.attempts_of(e))

    def active(self, a: int) -> bool:
        return self.attempt(a).status in (RUNNING, ZOMBIE)

    def in_flight(self, e: str) -> bool:
        return any(x.status == RUNNING for x in self.attempts_of(e))

    def acked(self, e: str) -> bool:
        return any(x.status == ACKED for x in self.attempts_of(e))

    def dropped(self, e: str) -> bool:
        return (not self.config.retry_forever and not self.acked(e) and not self.in_flight(e)
                and self.deliveries(e) == self.config.max_deliveries)

    def reusable(self, e: str) -> list[Attempt]:
        """RetryForever: attempts of e that are over and failed; a new delivery reuses the first."""
        return [x for x in self.attempts_of(e) if x.status in (FAILED, LATE, DEAD)]

    def can_deliver(self, e: str) -> bool:
        return (self.deliveries(e) < self.config.max_deliveries
                or (self.config.retry_forever and bool(self.reusable(e)))) and (
            self.deliveries(e) == 0
            or (not self.acked(e) and not self.in_flight(e))
            or self.config.duplicates
        )

    # -- moves ---------------------------------------------------------------

    def enabled(self) -> list[Move]:
        """Every move allowed now. Steps first, faults last: Hypothesis shrinks
        towards the start of a list, so failures shrink towards fewer faults."""
        ids = range(1, len(self.attempts) + 1)
        moves: list[Move] = [("step", a) for a in ids if self.active(a)]
        moves += [("deliver", e) for e in self.config.events if self.can_deliver(e)]
        if self.crashes < self.config.max_crashes:
            moves += [("crash", a) for a in ids if self.active(a)]
        if self.config.zombies:
            moves += [("timeout", a) for a in ids if self.attempt(a).status == RUNNING]
        return moves

    def apply(self, move: Move) -> tuple[str, int]:
        """Make a move. Returns the TLA action it was and the attempt it moved."""
        assert move in self.enabled(), f"{move} is not enabled"
        kind, arg = move
        if kind == "deliver":
            if self.deliveries(arg) < self.config.max_deliveries:
                x = Attempt(len(self.attempts) + 1, arg)
                self.attempts.append(x)
            else:  # RetryForever: the lowest reusable slot (its thread has ended)
                x = Attempt(self.reusable(arg)[0].id, arg)
                self.attempts[x.id - 1] = x
            x.start(self._run, self._respond_action, self._raise_action)
            return self._deliver_action, x.id
        x = self.attempt(arg)
        if kind == "step":
            action = x.next_action
            assert action is not None
            x.resume()
            if action in (self._respond_action, self._raise_action):
                x.status = LATE if x.status == ZOMBIE else ACKED if x.ok else FAILED
            return action, x.id
        if kind == "crash":
            x.resume(kill=True)
            x.status = DEAD
            self.crashes += 1
            return "Crash", x.id
        if kind == "timeout":
            x.status = ZOMBIE
            return "Timeout", x.id
        raise ValueError(move)

    def close(self) -> None:
        """End every thread still parked, e.g. when a run is cut short."""
        for x in self.attempts:
            if x.next_action is not None:
                x.resume(kill=True)


# -- step size -----------------------------------------------------------------


class PausingStore:
    """One attempt's view of a store: pauses before every call.

    `label(op, path)` names the TLA action the call corresponds to; op is
    "get", "set", "update" or "transaction" (path None). Calls inside a
    transaction do not pause: the transaction is one step.
    """

    def __init__(self, store: Any, pause: Pause, label: Callable[[str, str | None], str]) -> None:
        self._store = store
        self._pause = pause
        self._label = label

    def get(self, path: str) -> Any:
        self._pause(self._label("get", path))
        return self._store.get(path)

    def set(self, path: str, doc: Any) -> None:
        self._pause(self._label("set", path))
        self._store.set(path, doc)

    def update(self, path: str, fields: Any) -> None:
        self._pause(self._label("update", path))
        self._store.update(path, fields)

    @contextmanager
    def transaction(self) -> Iterator[Any]:
        self._pause(self._label("transaction", None))
        with self._store.transaction() as txn:
            yield txn


# -- from TLA+ behaviours back to moves ---------------------------------------------


def moves_from_states(states: list[tuple[str, dict[str, Any]]]) -> list[tuple[Move, str] | None]:
    """The harness moves behind a behaviour of a spec that EXTENDS Eventarc.

    states: (action name, variables) per state, as TLC prints a trace; the
    first is the initial state. TLC names the action but not its arguments
    (and calls Crash and Timeout "Environment"), so each move is read off what
    changed in `attempts` and `crashes`:
      one more attempt, or a failed one  ("deliver", e)
      running again (RetryForever)
      an attempt died, crashes + 1       ("crash", a)
      an attempt became a zombie         ("timeout", a)
      an attempt's pc moved              ("step", a), labelled with the action
    One entry per state after the first, with the move and the TLA action
    name; None where nothing changed (a terminating or stuttering step).
    """
    out: list[tuple[Move, str] | None] = []
    for (_, before), (action, after) in zip(states, states[1:]):
        old, new = before["attempts"], after["attempts"]
        if len(new) == len(old) + 1:
            out.append((("deliver", new[-1]["event"]), action))
            continue
        assert len(new) == len(old), f"{action}: attempts went from {len(old)} to {len(new)}"
        changed = [a for a in range(1, len(new) + 1) if new[a - 1] != old[a - 1]]
        if not changed:
            out.append(None)
            continue
        assert len(changed) == 1, f"{action}: attempts {changed} changed in one step"
        a = changed[0]
        if old[a - 1]["status"] in (FAILED, LATE, DEAD) and new[a - 1]["status"] == RUNNING:
            out.append((("deliver", new[a - 1]["event"]), action))  # a reused slot
        elif new[a - 1]["status"] == DEAD and after["crashes"] == before["crashes"] + 1:
            out.append((("crash", a), "Crash"))
        elif new[a - 1]["status"] == ZOMBIE and old[a - 1]["status"] == RUNNING:
            out.append((("timeout", a), "Timeout"))
        else:
            out.append((("step", a), action))
    return out
