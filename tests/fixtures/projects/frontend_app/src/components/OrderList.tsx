import { useEffect } from "react";
import { useOrders } from "../state/store";

export function OrderList() {
  const { orders, load, pay } = useOrders();
  useEffect(() => { load(); }, [load]);
  return (
    <ul>
      {orders.map((o) => (
        <li key={o.id}>
          {o.customer}: {o.total} ({o.status})
          {o.status !== "paid" && <button onClick={() => pay(o.id)}>Mark paid</button>}
        </li>
      ))}
    </ul>
  );
}
