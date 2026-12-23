const express = require("express");
const app = express();
const api = express.Router();

app.get("title");
app.set("title", "Orders");
api.get("/orders", listOrders);
api.post("/orders", auth, createOrder);
api
  .route("/orders/:id")
  .get(getOrder)
  .put(auth, updateOrder);
app.all("/health", (req, res) => res.send("ok"));
app.use("/api/", api);
app.listen(3000);
