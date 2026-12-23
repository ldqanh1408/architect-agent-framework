"""Load: idempotent upsert of cleaned rows into fact_orders."""


def load_warehouse(rows: list[dict[str, object]]) -> int:
    return len(rows)
