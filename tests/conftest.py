"""A tiny local HTTP server so CLI tests exercise real HTTP without the network."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"ok": True, "path": self.path}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("X-Trace", "abc123")  # stable header for assertions
        self.send_header("Date", self.date_time_string())  # volatile: must be ignored
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        body = json.dumps({"ok": True, "method": "POST", "path": self.path}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("X-Trace", "abc123")
        self.send_header("Date", self.date_time_string())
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
