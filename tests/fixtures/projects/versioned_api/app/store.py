"""The books the service knows about (kept in memory)."""

BOOKS = [
    {"id": "b1", "title": "Dune", "author": "Frank Herbert"},
    {"id": "b2", "title": "Neuromancer", "author": "William Gibson"},
    {"id": "b3", "title": "Solaris", "author": "Stanislaw Lem"},
]
PAGE_SIZE = 2


def page(cursor: str | None) -> dict:
    """One page of version 2: the items after `cursor`, the total, and where the next page starts."""
    start = next((i + 1 for i, book in enumerate(BOOKS) if book["id"] == cursor), 0)
    items = BOOKS[start : start + PAGE_SIZE]
    more = start + PAGE_SIZE < len(BOOKS)
    return {"items": items, "total": len(BOOKS), "next_cursor": items[-1]["id"] if more else None}
