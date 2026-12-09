"""The whole system, wired: one store, the bus, Orders, and the loyalty worker
subscribed to the bus as "loyalty". Probes can subscribe alongside it.

    with System(deliver_before_publish_returns=True) as system:
        system.orders.place("o1", "u1", 10)
        system.bus.wait_idle()
"""

from __future__ import annotations

from typing import Any

from store import Store

from services.bus import Bus
from services.orders import Orders
from services.probe import Probe
from services.web import Service
from services.worker import Worker


class System:
    def __init__(self, **bus_options: Any) -> None:
        self.store = Store()
        self.bus = Bus(**bus_options)
        self.worker = Worker(self.store)
        self.orders = Orders(self.store, self.bus.url)
        self.bus.subscribe("loyalty", self.worker.url + "/events")
        self._services: list[Service] = [self.orders, self.worker, self.bus]

    def probe(self, name: str, **options: Any) -> Probe:
        """A probe subscribed to the bus as `name`. Subscribe before publishing."""
        p = Probe(**options)
        self.bus.subscribe(name, p.url)
        self._services.append(p)
        return p

    def close(self) -> None:
        for s in self._services:
            s.close()

    def __enter__(self) -> System:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()
