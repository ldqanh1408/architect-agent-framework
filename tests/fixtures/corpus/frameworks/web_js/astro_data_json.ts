import type { APIRoute } from "astro";

export const GET: APIRoute = () => new Response(JSON.stringify({ ok: true }));

export const ALL: APIRoute = ({ request }) => new Response(request.method);
