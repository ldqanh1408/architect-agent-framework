import express from "express";
import { Route, Routes } from "react-router-dom";

export const apiRouter = express.Router();

apiRouter.get("/api/health", (_req, res) => {
  res.json({ ok: true });
});

export async function loadOrders(): Promise<unknown> {
  const response = await fetch("/api/orders");
  return response.json();
}

export function OrdersView() {
  return <section>Orders</section>;
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/orders" element={<OrdersView />} />
    </Routes>
  );
}
