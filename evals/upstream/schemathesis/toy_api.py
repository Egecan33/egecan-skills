"""Tiny loopback inventory API with one planted contract violation.

Standard library only. Binds 127.0.0.1. GET /stock/{sku} is declared to return
an integer quantity; the planted bug returns it as a string when stock is zero.
"""
import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, HTTPServer

SKU = re.compile(r"^/stock/([a-z]{1,8})$")


def quantity_for(sku):
    return sum(sku.encode()) % 5


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body, headers=None):
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def do_GET(self):
        match = SKU.match(self.path)
        if not match:
            self._send(404, {"error": "unknown sku"})
            return
        quantity = quantity_for(match.group(1))
        # Planted defect: zero stock is serialized as the string "0".
        self._send(200, {"quantity": quantity if quantity else str(quantity)})

    def _not_allowed(self):
        self._send(405, {"error": "method not allowed"}, {"Allow": "GET"})

    do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_HEAD = do_TRACE = _not_allowed

    def log_message(self, *args):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    HTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
