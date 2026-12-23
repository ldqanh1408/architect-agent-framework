import { index, layout, prefix, route } from "@react-router/dev/routes";

export default [
  index("./home.tsx"),
  layout("./auth.tsx", [
    route("login", "./login.tsx"),
  ]),
  ...prefix("admin", [
    route("users", "./users.tsx"),
  ]),
  route("orders", "./orders.tsx", [
    index("./orders-index.tsx"),
    route(":id", "./order.tsx"),
  ]),
];
