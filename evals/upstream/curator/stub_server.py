"""Loopback stand-in for an OpenAI-compatible chat endpoint. Not a model.

Standard library only, binds 127.0.0.1. It returns canned JSON keyed by the
row marker in the prompt, including two planted bad generations, and counts
the requests it receives (GET /stats).
"""
import argparse
import json
import re
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

CANNED = {
    "q1": {"answer": "14 days", "answerable": True, "evidence": "section-1"},
    # Planted defect: well-formed, cited, and not supported by the source.
    "q2": {"answer": "30 days", "answerable": True, "evidence": "section-1"},
    "q3": {"answer": "", "answerable": False, "evidence": "section-1"},
    # Planted defect: cites a locator the source does not have.
    "q4": {"answer": "14 days", "answerable": True, "evidence": "section-9"},
}
STATS = {"chat_completions": 0, "other": 0, "paths": []}


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body):
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path == "/stats":
            self._send(200, STATS)
            return
        STATS["other"] += 1
        STATS["paths"].append(f"GET {self.path}")
        self._send(200, {"object": "list", "data": [{"id": "local-stub", "object": "model"}]})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        request = json.loads(self.rfile.read(length) or b"{}")
        if not self.path.endswith("/chat/completions"):
            STATS["other"] += 1
            STATS["paths"].append(f"POST {self.path}")
            self._send(404, {"error": {"message": "not implemented by the stub"}})
            return
        STATS["chat_completions"] += 1
        text = json.dumps(request.get("messages", []))
        marker = re.search(r"ROW=(q\d+)", text)
        content = json.dumps(CANNED.get(marker.group(1) if marker else "", {"answer": "", "answerable": False,
                                                                           "evidence": ""}))
        self._send(200, {
            "id": f"stub-{STATS['chat_completions']}", "object": "chat.completion",
            "created": int(time.time()), "model": request.get("model", "local-stub"),
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        })

    def log_message(self, *args):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    HTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
