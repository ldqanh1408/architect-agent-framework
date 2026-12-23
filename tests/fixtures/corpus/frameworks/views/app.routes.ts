import { Routes, RouterModule, provideRouter } from "@angular/router";

export const routes: Routes = [
  { path: "", component: Home },
  { path: "old", redirectTo: "/orders", pathMatch: "full" },
  {
    path: "orders",
    children: [
      { path: ":id", component: OrderDetail },
    ],
  },
  { path: "admin", loadChildren: () => import("./admin") },
];

export const mod = RouterModule.forRoot([{ path: "settings", component: Settings }]);
export const prov = provideRouter([{ path: "profile", component: Profile }]);
