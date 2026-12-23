import { createRouter, createWebHistory } from "vue-router";

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/old", redirect: "/orders" },
    {
      path: "/orders",
      component: Orders,
      children: [
        { path: "", component: OrderList },
        { path: ":id", component: OrderDetail },
      ],
    },
  ],
});
