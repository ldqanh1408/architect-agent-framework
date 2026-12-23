import { json } from "@sveltejs/kit";
import type { RequestHandler } from "./$types";

export const GET: RequestHandler = async ({ params }) => json({ id: params.id });

export async function fallback({ request }) {
  return new Response(request.method);
}
