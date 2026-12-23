# Library API

A small HTTP service that lists books. It serves two versions side by side: `/v1/books` returns a plain list, and `/v2/books` returns a page with a total and a cursor. `/v1/` is kept for old clients and is announced as deprecated in `openapi.yaml`.

Run it with `python -m app.server` (port 8080).
