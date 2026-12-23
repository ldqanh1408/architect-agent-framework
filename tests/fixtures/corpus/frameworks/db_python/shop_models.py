from django.db import models


class Product(models.Model):
    sku = models.CharField(max_length=32, unique=True)
    price = models.DecimalField(max_digits=10, decimal_places=2, db_column="unit_price")
    tags = models.ManyToManyField("Tag")

    class Meta:
        db_table = "shop_product"
        ordering = ["sku"]


class Order(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    quantity = models.PositiveIntegerField()


class TimeStamped(models.Model):
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True


class ProductProxy(Product):
    class Meta:
        proxy = True


class Coupon(models.Model):
    code = models.CharField(max_length=16)

    class Meta:
        proxy = True
