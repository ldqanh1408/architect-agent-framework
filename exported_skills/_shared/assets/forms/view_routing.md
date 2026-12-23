# Form Guidance: view_routing

## Class
Page Class: `mechanism`

## Purpose
Client view routes, hierarchy and navigation guards.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `typescript` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `typescript`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```typescript
export const routes = [
  { path: "/", component: HomeView, exact: true },
  { path: "/dashboard", component: DashboardView, beforeEnter: requireAuthGuard },
  { path: "/settings", component: SettingsView, beforeEnter: requireRoleGuard("admin") },
  { path: "*", component: NotFoundView }
];
```
