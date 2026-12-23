import acme from "acme";
const c = acme.client();
c.fetch("/orders");
c.fetch("https://api.example.com/o");
c.fetch(`${base}/o`);
c.fetch(`/o/${id}`);
