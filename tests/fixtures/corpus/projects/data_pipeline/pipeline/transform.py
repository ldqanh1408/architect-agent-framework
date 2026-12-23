"""Transform: deduplicate orders and normalise currencies."""


def clean_orders(rows):
    seen, out = set(), []
    for row in rows:
        if row["order_id"] not in seen:
            seen.add(row["order_id"])
            out.append({**row, "amount_eur": float(row["amount"]) * float(row.get("fx", 1))})
    return out
