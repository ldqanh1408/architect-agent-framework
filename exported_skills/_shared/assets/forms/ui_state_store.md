# Form Guidance: ui_state_store

## Class
Page Class: `mechanism`

## Purpose
Client UI state store actions, mutations and selectors.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `typescript` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `typescript`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```typescript
interface AppState {
  user: UserProfile | null;
  theme: "light" | "dark";
  notifications: NotificationItem[];
}

export const selectActiveNotifications = (state: AppState) => state.notifications.filter(n => !n.read);
export const createStore = () => ({ /* store implementation */ });
```
