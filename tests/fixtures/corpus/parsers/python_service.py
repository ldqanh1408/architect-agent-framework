import enum
from dataclasses import dataclass


class InvoiceRow:
    __tablename__ = "invoices"
    id = None
    customer_id = None
    status = None


class InvoiceStatus(str, enum.Enum):
    DRAFT = "draft"
    ISSUED = "issued"
    VOID = "void"


@dataclass
class LineItem:
    sku: str
    qty: int
    unit_price: float


class Helper:
    pass


@router.post("/invoices")
def create_invoice(item: LineItem):
    return item


@cached
def compute_tax(amount: float) -> float:
    return amount * 0.1
