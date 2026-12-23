"""Extract: read the daily order export partition from object storage."""


def extract_orders(ds: str = '2026-01-01') -> str:
    return f"s3://exports/orders/{ds}/orders.csv"
