export interface Order {
  id: number;
  customer: string;
  total: number;
  status: string;
}

const BASE = "/orders";

export async function fetchOrders(): Promise<Order[]> {
  const res = await fetch(BASE);
  return res.json();
}

export async function payOrder(id: number): Promise<Order> {
  const res = await fetch(`${BASE}/${id}/pay`, { method: "POST" });
  return res.json();
}
