import { http, HttpResponse } from "msw";

export const handlers = [
  http.get("/user", () => HttpResponse.json({ name: "a" })),
  http.post("/login", async () => HttpResponse.json({ ok: true })),
];
