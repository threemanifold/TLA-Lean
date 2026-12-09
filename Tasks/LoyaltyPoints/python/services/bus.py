"""A message bus with at-least-once push delivery, like Pub/Sub push (which Eventarc uses).

Written from what the real bus promises, not from the model
(lib/tla/Eventarc.tla), so a test against it can disagree with the model.

  POST /publish {"data": {...}}  ->  200 {"id": "m1"}

Every message is pushed to every subscription, each on its own:
POST <url> {"id", "data", "delivery"}, where delivery counts from 1. A 2xx
answer acks it. A non-2xx answer, a dropped connection, or no answer within
the ack deadline counts as failed, and the message is pushed again after
retry_delay, up to max_deliveries times; after that it is dead-lettered.
A push that timed out is not cancelled: the subscriber may still be running
it when the next push arrives, as with the real bus.

Hook, for tests, to force one legal schedule: deliver_before_publish_returns.
The real bus may push a message before the publisher has its answer; with
this set it always does: publish answers only once the first push to every
subscription is over.
"""

from __future__ import annotations

import http.client
import itertools
import threading
import time
import urllib.error
from dataclasses import dataclass

from services.web import Json, Service, post


@dataclass(frozen=True)
class Delivery:
    subscription: str
    message: str  # the message id
    data: Json
    n: int  # 1 for the first push of the message to this subscription
    outcome: str  # "acked", "failed" (non-2xx), "hung up" or "timed out"


class Bus(Service):
    def __init__(self, ack_deadline: float = 2.0, max_deliveries: int = 5, retry_delay: float = 0.01,
                 deliver_before_publish_returns: bool = False) -> None:
        self.ack_deadline = ack_deadline
        self.max_deliveries = max_deliveries
        self.retry_delay = retry_delay
        self.deliver_before_publish_returns = deliver_before_publish_returns
        self.subscriptions: dict[str, str] = {}  # name -> push URL
        self.published: list[Json] = []  # {"id", "data"}, in publish order
        self.deliveries: list[Delivery] = []  # every push, in the order they ended
        self.dead: list[tuple[str, str]] = []  # (subscription, message id)
        self._cond = threading.Condition()
        self._pending = 0  # (message, subscription) pairs not yet acked or dead-lettered
        self._ids = itertools.count(1)
        super().__init__()

    def subscribe(self, name: str, url: str) -> None:
        self.subscriptions[name] = url

    def handle(self, path: str, body: Json) -> tuple[int, Json]:
        if path != "/publish":
            return 404, {"error": path}
        return 200, {"id": self.publish(body["data"])}

    def publish(self, data: Json) -> str:
        with self._cond:
            mid = f"m{next(self._ids)}"
            self.published.append({"id": mid, "data": data})
            self._pending += len(self.subscriptions)
        first_pushes = []
        for name, url in self.subscriptions.items():
            first_push = threading.Event()
            first_pushes.append(first_push)
            threading.Thread(target=self._deliver, args=(name, url, mid, data, first_push), daemon=True).start()
        if self.deliver_before_publish_returns:
            for first_push in first_pushes:
                first_push.wait()
        return mid

    def _deliver(self, name: str, url: str, mid: str, data: Json, first_push: threading.Event) -> None:
        try:
            for n in range(1, self.max_deliveries + 1):
                outcome = self._push(url, {"id": mid, "data": data, "delivery": n})
                with self._cond:
                    self.deliveries.append(Delivery(name, mid, data, n, outcome))
                first_push.set()
                if outcome == "acked":
                    return
                time.sleep(self.retry_delay)
            with self._cond:
                self.dead.append((name, mid))
        finally:
            first_push.set()
            with self._cond:
                self._pending -= 1
                self._cond.notify_all()

    def _push(self, url: str, body: Json) -> str:
        try:
            post(url, body, timeout=self.ack_deadline)
            return "acked"
        except urllib.error.HTTPError:
            return "failed"
        except TimeoutError:
            return "timed out"
        except urllib.error.URLError as e:
            return "timed out" if isinstance(e.reason, TimeoutError) else "hung up"
        except (ConnectionError, http.client.HTTPException):
            return "hung up"

    def wait_idle(self, timeout: float = 10.0) -> None:
        """Block until every message is acked or dead-lettered on every subscription."""
        with self._cond:
            if not self._cond.wait_for(lambda: self._pending == 0, timeout):
                raise TimeoutError(f"bus still busy after {timeout}s: {self._pending} pending")

    def pushes(self, subscription: str) -> dict[str, list[Delivery]]:
        """The pushes to one subscription, by message id, in delivery order."""
        out: dict[str, list[Delivery]] = {}
        for d in sorted(self.deliveries, key=lambda d: d.n):
            if d.subscription == subscription:
                out.setdefault(d.message, []).append(d)
        return out
