"""HTTP routes: `/v1/books` (deprecated plain list) and `/v2/books` (paged), `/v2/books/<id>`."""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

from app import store


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
        url = urlparse(self.path)
        if url.path == "/v1/books":
            return self._send(200, store.BOOKS, {"Deprecation": "true"})
        if url.path == "/v2/books":
            return self._send(200, store.page(parse_qs(url.query).get("cursor", [None])[0]))
        if url.path.startswith("/v2/books/"):
            wanted = url.path.rsplit("/", 1)[1]
            book = next((b for b in store.BOOKS if b["id"] == wanted), None)
            return self._send(200, book) if book else self._send(404, {"error": "no such book"})
        return self._send(404, {"error": "not found"})

    def _send(self, status: int, body: object, headers: dict | None = None) -> None:
        payload = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(payload)


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 8080), Handler).serve_forever()
