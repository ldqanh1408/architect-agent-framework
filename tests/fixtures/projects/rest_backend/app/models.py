"""Persistent and transport models of an order."""

from pydantic import BaseModel
from sqlalchemy import Column, Float, Integer, String

from app.db import Base


class OrderRow(Base):
    __tablename__ = "orders"
    id = Column(Integer, primary_key=True)
    customer = Column(String, nullable=False)
    total = Column(Float, nullable=False)
    status = Column(String, nullable=False, default="created")


class OrderIn(BaseModel):
    customer: str
    total: float


class OrderOut(OrderIn):
    id: int
    status: str
