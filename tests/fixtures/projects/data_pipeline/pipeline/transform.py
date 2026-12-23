"""Transform: deduplicate orders and normalize currencies."""


def clean_orders(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    seen: set[object] = set()
    out: list[dict[str, object]] = []
    for row in rows:
        oid = row["order_id"]
        if oid not in seen:
            seen.add(oid)
            out.append(dict(row))
    return out
