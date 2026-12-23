"""Billing worker persisting settlement state and notifying downstream accounting."""

import httpx


def settle_invoice(invoice_id: str, total_cents: int) -> int:
    """Send settlement confirmation to external accounting webhook."""
    response = httpx.post(
        "https://accounting.partner.test/v1/settlements",
        json={"invoice_id": invoice_id, "total_cents": total_cents},
        timeout=3.0,
    )
    return response.status_code
