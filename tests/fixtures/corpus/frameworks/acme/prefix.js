import acme from "acme";
const app = acme();
const r = acme.router("/api/");
r.get("/x", h);
app.group("/g/", () => {
  app.get("/y", h);
});
