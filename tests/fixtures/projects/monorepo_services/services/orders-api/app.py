"""Orders API service exposing HTTP endpoints and delegating charges to an external provider."""

from fastapi import APIRouter, FastAPI
import httpx

from shared_models.models import CustomerRef, Money, OrderRecord

app = FastAPI(title="Orders API", version="1.0.0")
router = APIRouter(prefix="/v1/orders")


@router.get("/{order_id}")
def get_order(order_id: str) -> dict[str, object]:
    return {"order_id": order_id, "status": "pending"}


@router.post("")
def create_order(customer_id: str, total_cents: int) -> dict[str, object]:
    record = OrderRecord(
        order_id="ord-1",
        customer=CustomerRef(customer_id=customer_id, email="buyer@example.test"),
        amount=Money(currency="USD", cents=total_cents),
    )
    response = httpx.post(
        "https://payments.partner.test/v1/charges",
        json={"order_id": record.order_id, "cents": record.amount.cents},
        timeout=2.0,
    )
    return {"order_id": record.order_id, "charge_status": response.status_code}


app.include_router(router)
