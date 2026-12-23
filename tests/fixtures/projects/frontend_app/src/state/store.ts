import { create } from "zustand";
import { fetchOrders, payOrder, Order } from "../api/client";

interface OrdersState {
  orders: Order[];
  load: () => Promise<void>;
  pay: (id: number) => Promise<void>;
}

export const useOrders = create<OrdersState>((set) => ({
  orders: [],
  load: async () => set({ orders: await fetchOrders() }),
  pay: async (id) => {
    const updated = await payOrder(id);
    set((s) => ({ orders: s.orders.map((o) => (o.id === id ? updated : o)) }));
  },
}));
