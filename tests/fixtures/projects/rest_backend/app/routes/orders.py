"""HTTP routes of the orders resource."""

from fastapi import APIRouter, HTTPException

from app.db import SessionLocal
from app.models import OrderIn, OrderOut, OrderRow

router = APIRouter()


@router.get("", response_model=list[OrderOut])
def list_orders() -> list[OrderRow]:
    with SessionLocal() as session:
        return session.query(OrderRow).all()


@router.post("", response_model=OrderOut, status_code=201)
def create_order(order: OrderIn) -> OrderRow:
    with SessionLocal() as session:
        row = OrderRow(customer=order.customer, total=order.total)
        session.add(row)
        session.commit()
        session.refresh(row)
        return row


@router.post("/{order_id}/pay", response_model=OrderOut)
def pay_order(order_id: int) -> OrderRow:
    with SessionLocal() as session:
        row = session.get(OrderRow, order_id)
        if row is None:
            raise HTTPException(status_code=404, detail="order not found")
        row.status = "paid"
        session.commit()
        return row
