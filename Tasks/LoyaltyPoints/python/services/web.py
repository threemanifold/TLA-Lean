"""What every service shares: a JSON-over-HTTP server on a free localhost port, and a client call."""

from __future__ import annotations

import json
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

Json = dict[str, Any]


class HangUp(BaseException):
    """Raised inside a service to drop the connection without answering: how a
    process that crashed mid-request looks from outside. A BaseException, so
    no `except Exception` on the way turns it into an answer."""


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):  # a client that gave up: not our error
        pass


class Service:
    """An HTTP service on 127.0.0.1, served from a background thread.

    Subclasses define handle(path, body) -> (status, reply). An exception
    from handle answers 500; HangUp answers nothing.
    """

    def __init__(self) -> None:
        service = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                try:
                    status, reply = service.handle(self.path, body)
                except HangUp:
                    self.close_connection = True
                    return
                except Exception as e:
                    status, reply = 500, {"error": repr(e)}
                data = json.dumps(reply).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format: str, *args: Any) -> None:
                pass

        self._server = _Server(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def handle(self, path: str, body: Json) -> tuple[int, Json]:
        raise NotImplementedError

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


def post(url: str, body: Json, timeout: float = 5.0) -> Json:
    """POST body as JSON; returns the JSON reply. A non-2xx answer raises urllib.error.HTTPError."""
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read() or b"{}")
