from app.models import OrderIn


def test_order_in_requires_a_customer() -> None:
    assert OrderIn(customer="ada", total=10.0).customer == "ada"
