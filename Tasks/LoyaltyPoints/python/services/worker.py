"""The loyalty worker: the push endpoint that runs the handler.

  POST /events {"id", "data": {"order_id"}, "delivery"}
    ->  200 if loyalty.handle_order_paid returns, 500 if it raises

Fault hook, for tests: inject(kind, at=n) makes the next delivery fail right
before its n-th store call (get, set, update or transaction: the steps the
model counts).
  "raise"  the call raises StoreUnavailable, like a transient store error
  "die"    the worker hangs up without answering, as a process that crashed
           there; what the handler wrote before stays written
"""

from __future__ import annotations

import threading
from collections import deque
from typing import Any

import loyalty
from store import Store

from services.web import HangUp, Json, Service


class StoreUnavailable(Exception):
    pass


class Worker(Service):
    def __init__(self, store: Store) -> None:
        self.store = store
        self._faults: deque[tuple[str, int]] = deque()
        self._lock = threading.Lock()
        super().__init__()

    def inject(self, kind: str, at: int = 1) -> None:
        assert kind in ("raise", "die") and at >= 1, (kind, at)
        with self._lock:
            self._faults.append((kind, at))

    def handle(self, path: str, body: Json) -> tuple[int, Json]:
        if path != "/events":
            return 404, {"error": path}
        with self._lock:
            fault = self._faults.popleft() if self._faults else None
        store: Any = self.store if fault is None else _Faulty(self.store, *fault)  # duck-typed Store
        loyalty.handle_order_paid(store, loyalty.OrderPaid(body["data"]["order_id"]))
        return 200, {}


class _Faulty:
    """The store, failing right before the at-th call."""

    def __init__(self, store: Store, kind: str, at: int) -> None:
        self._store, self._kind, self._at, self._calls = store, kind, at, 0

    def _call(self) -> None:
        self._calls += 1
        if self._calls == self._at:
            raise HangUp() if self._kind == "die" else StoreUnavailable()

    def get(self, *args: Any) -> Any:
        self._call()
        return self._store.get(*args)

    def set(self, *args: Any) -> Any:
        self._call()
        return self._store.set(*args)

    def update(self, *args: Any) -> Any:
        self._call()
        return self._store.update(*args)

    def transaction(self) -> Any:
        self._call()
        return self._store.transaction()
