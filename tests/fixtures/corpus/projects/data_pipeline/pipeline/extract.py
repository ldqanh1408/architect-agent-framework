"""Extract: read the daily order export from object storage."""


def extract_orders(ds=None):
    return f"s3://exports/orders/{ds}/orders.csv"
