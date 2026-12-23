export async function GET(request: Request) {
  return Response.json({ id: 1 });
}

export const DELETE = async () => new Response(null, { status: 204 });

export const dynamic = "force-dynamic";

function helper() {}
