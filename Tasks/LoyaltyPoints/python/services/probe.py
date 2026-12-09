"""A subscriber for tests: records every push it gets, and what it saw at that moment.

  POST / {"id", "data", "delivery"}  ->  as answer(body) says

look(data) runs on each push, and its result is recorded with the push: e.g.
the order's document, read from the store when the event arrived.
answer(body) picks the reply:
  "ack"      200
  "fail"     500
  "hang up"  no answer, the connection dropped
  "slow"     200, but only after `slow` seconds (past the bus's ack deadline)
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable

from services.web import HangUp, Json, Service


class Probe(Service):
    def __init__(self, look: Callable[[Json], Any] = lambda data: None,
                 answer: Callable[[Json], str] = lambda body: "ack", slow: float = 1.0) -> None:
        self.look, self.answer, self.slow = look, answer, slow
        self.seen: list[Json] = []  # {"id", "data", "delivery", "look"}, in arrival order
        self._lock = threading.Lock()
        super().__init__()

    def handle(self, path: str, body: Json) -> tuple[int, Json]:
        looked = self.look(body["data"])
        with self._lock:
            self.seen.append({**body, "look": looked})
        match self.answer(body):
            case "ack":
                return 200, {}
            case "fail":
                return 500, {"error": "probe told to fail"}
            case "hang up":
                raise HangUp()
            case "slow":
                time.sleep(self.slow)
                return 200, {}
            case other:
                raise ValueError(other)
