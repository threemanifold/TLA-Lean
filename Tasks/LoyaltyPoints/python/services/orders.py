"""The Orders service: places paid orders and announces them.

  POST /orders {"order_id", "user_id", "points"}  ->  201
    stores orders/<order_id> as PAID, then publishes {"order_id"} (OrderPaid)

The model of the loyalty handler takes the order of these two steps for
granted: in tla/LoyaltyPoints.tla every order is stored before any delivery
(Init). Nothing in loyalty.py makes that true; this service does.
"""

from __future__ import annotations

from loyalty import PAID, order_path
from store import Store

from services.web import Json, Service, post


class Orders(Service):
    def __init__(self, store: Store, bus_url: str) -> None:
        self.store = store
        self.bus_url = bus_url
        super().__init__()

    def handle(self, path: str, body: Json) -> tuple[int, Json]:
        if path != "/orders":
            return 404, {"error": path}
        order_id = body["order_id"]
        self.store.set(order_path(order_id), {"user_id": body["user_id"], "points": body["points"], "status": PAID})
        post(self.bus_url + "/publish", {"data": {"order_id": order_id}})
        return 201, {"order_id": order_id}

    def place(self, order_id: str, user_id: str, points: int) -> None:
        """Client side: place an order through the HTTP API."""
        post(self.url + "/orders", {"order_id": order_id, "user_id": user_id, "points": points})
