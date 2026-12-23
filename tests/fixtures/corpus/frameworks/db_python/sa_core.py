import sqlalchemy as sa
from sqlalchemy import Column, Integer, MetaData, String, Table
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

metadata = MetaData()

orders = Table(
    "orders",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("customer_name", String(80)),
)

audit = sa.Table("audit_log", metadata, sa.Column("event", String))

TABLE_NAME = "dynamic"
dynamic = Table(TABLE_NAME, metadata, Column("id", Integer))


class Base(DeclarativeBase):
    pass


class Customer(Base):
    __tablename__ = "customers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column("full_name", String(80))
    email = Column("email_address", String)
    nickname: Mapped[str]
    orders: Mapped[list["OrderRow"]] = relationship(back_populates="customer")


class Plain:
    __tablename__ = "not_a_model_attribute_only"


class Unnamed(Base):
    __abstract__ = True
    id: Mapped[int] = mapped_column(primary_key=True)
