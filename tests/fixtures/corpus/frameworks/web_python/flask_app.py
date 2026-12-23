from flask import Blueprint, Flask

app = Flask(__name__)
orders = Blueprint("orders", __name__, url_prefix="/orders")
users = Blueprint("users", __name__, url_prefix="/people")


@app.route("/")
def index():
    return "home"


@orders.route("/<int:order_id>", methods=["GET", "PUT"])
def order(order_id):
    return ""


@orders.post("/")
def create_order():
    return ""


@users.get("/<name>")
def user(name):
    return name


@app.route("/dyn", methods=METHODS)
def dyn():
    return ""


app.add_url_rule("/users/", view_func=UserAPI.as_view("users"))
app.add_url_rule("/about", view_func=about, methods=["GET"])
app.add_url_rule("/plain", "plain", plain)
app.register_blueprint(orders)
app.register_blueprint(users, url_prefix="/users")
