"""Orders FastAPI + SQLAlchemy service for polyglot_cf_e2e."""

from __future__ import annotations

from enum import Enum

from fastapi import Depends, FastAPI
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import Column, Integer, String
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class OrderStatus(Enum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    CLOSED = "closed"


class OrderRow(Base):
    __tablename__ = "orders"
    id = Column(Integer, primary_key=True)
    customer_id = Column(String)
    status = Column(String)


oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token")
app = FastAPI()


@app.get("/api/orders")
def list_orders(token: str = Depends(oauth2_scheme)) -> list[dict[str, str]]:
    return []


@app.post("/api/orders")
def create_order(token: str = Depends(oauth2_scheme)) -> dict[str, str]:
    return {"status": "submitted"}
