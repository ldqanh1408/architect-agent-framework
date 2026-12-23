import { defineStore } from "pinia";

const dynId = getId();
export const useCart = defineStore("cart", { state: () => ({ items: [] }) });
export const useCheckout = defineStore({ id: "checkout", state: () => ({}) });
export const useDyn = defineStore(dynId, {});
