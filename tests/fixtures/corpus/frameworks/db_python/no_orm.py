"""Look-alikes without an ORM import: none of them is a table or an entity of a model."""


class InvoiceRow(Base):
    __tablename__ = "invoices"
    id = Column(Integer, primary_key=True)


class Hero(SQLModel, table=True):
    name: str


class Post(db.Model):
    title = db.Column(db.String)


class Product(models.Model):
    sku = models.CharField(max_length=32)

    class Meta:
        db_table = "products"


orders = Table("orders", metadata, Column("id", Integer))
