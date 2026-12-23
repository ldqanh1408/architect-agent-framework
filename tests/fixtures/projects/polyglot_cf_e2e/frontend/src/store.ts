import { defineStore } from "pinia";

export const useOrdersStore = defineStore("orders", {
  state: () => ({
    items: [] as string[],
  }),
});
