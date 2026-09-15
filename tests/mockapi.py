"""A minimal stand-in for a datalab API, for offline tests.

Serves the fixtures in tests/fixtures/ and records any POST it receives, so a
test can assert that a preview sent nothing. Stdlib only.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures"
POSTS: list[dict] = []

INFO = {"data": {"attributes": {
    "identifier_prefix": "testinst", "server_version": "0.0.0-test",
    "datamodel_version": "0.0.0-test", "available_api_versions": ["0.1.0"],
}}}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # keep the test output quiet
        pass

    def _send(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/info":
            return self._send(INFO)
        if path.startswith("/item-graph"):
            # Scoped and global return the same shape; the fixture stands in for both.
            return self._send(json.loads((FIXTURES / "item-graph.json").read_text()))
        if path == "/get-current-user/":
            return self._send({"display_name": "Test User", "immutable_id": "u1"})
        if path == "/samples/":
            items = json.loads((FIXTURES / "listing-samples.json").read_text())
            return self._send({"samples": items, "status": "success"})
        if path == "/starting-materials/":
            items = json.loads((FIXTURES / "listing-starting-materials.json").read_text())
            return self._send({"items": items, "status": "success"})
        if path.startswith("/files/"):
            body = b"2.0 100.0\n2.1 150.0\n2.2 120.0\n"
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path.startswith("/get-item-data/"):
            item_id = path.rsplit("/", 1)[-1]
            data = json.loads((FIXTURES / "item.json").read_text())
            if item_id != data["item_data"]["item_id"]:
                return self._send({"status": "error", "message": "not found"}, 404)
            return self._send(data)
        self._send({"status": "error", "message": "no such route"}, 404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        POSTS.append({"path": self.path, "body": json.loads(self.rfile.read(n) or b"{}"),
                      "auth": self.headers.get("DATALAB-API-KEY")})
        self._send({"status": "success"})


class MockServer:
    def __enter__(self):
        POSTS.clear()
        self.httpd = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()

    @property
    def posts(self):
        return POSTS
