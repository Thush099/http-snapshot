"""A tiny local HTTP server so CLI tests exercise real HTTP without the network."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/binary":
            self._send(200, "image/jpeg", b"\xff\xd8binary-bytes\x00")
            return
        self._send(200, "application/json", json.dumps({"ok": True, "path": self.path}).encode())

    def do_POST(self):
        body = json.dumps({"ok": True, "method": "POST", "path": self.path}).encode()
        self._send(200, "application/json", body)

    def _send(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("X-Trace", "abc123")  # stable header for assertions
        self.send_header("Date", self.date_time_string())  # volatile: must be ignored
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture()
def local_server():
    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
