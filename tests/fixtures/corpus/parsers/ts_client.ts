import axios from "axios";
import { localHelper } from "./local";

export interface Order {
  id: string;
  total: number;
}

export type Money = {
  amount: number;
  currency: string;
};

export enum PaymentState {
  Pending = "pending",
  Settled = "settled",
}

export async function submitOrder(order: Order) {
  const quote = await fetch("/api/quotes");
  const paid = await axios.post("/api/payments", order);
  return { quote, paid };
}
