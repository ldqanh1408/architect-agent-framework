import functools

router = make_router()
app = make_app()


@router.post("/invoices")
def create_invoice():
    return None


@app.route("/x", methods=["GET"])
def x():
    return None


@app.api_route("/y")
def y():
    return None


app.add_url_rule("/z", view_func=x)

urlpatterns = [path("orders/", x)]
