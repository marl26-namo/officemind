import { authorised } from "@/lib/db";
import { putRow, readDef, rowsOf } from "@/lib/tables";

export const dynamic = "force-dynamic";

const deny = () => Response.json({ error: "Wrong API key" }, { status: 401 });

// A webhook writes one row, or many rows at once.
export async function POST(req: Request, { params }: { params: Promise<{ name: string }> }) {
  if (!authorised(req)) return deny();
  const { name } = await params;
  const body = (await req.json().catch(() => null)) as
    { data?: Record<string, unknown>; rows?: Record<string, unknown>[]; key?: string } | null;
  if (!body) return Response.json({ error: "Bad request" }, { status: 400 });
  const given = Array.isArray(body.rows) ? body.rows : body.data ? [body.data] : [];
  if (!given.length) return Response.json({ error: "Send data or rows" }, { status: 400 });
  const key = body.key ? String(body.key) : "id";
  const columns = Object.keys(given[0]).map((n) => ({ name: n, type: "text" as const }));
  let saved = 0;
  try {
    const def = readDef({ name, key, columns });
    for (const row of given) {
      await putRow(name, def, row);
      saved += 1;
    }
  } catch (e) {
    console.error(e);
    return Response.json({ error: (e as Error).message }, { status: 400 });
  }
  return Response.json({ ok: true, saved });
}

// The desktop app reads the rows back.
export async function GET(req: Request, { params }: { params: Promise<{ name: string }> }) {
  if (!authorised(req)) return deny();
  const { name } = await params;
  const since = Number(new URL(req.url).searchParams.get("since") ?? "0") || 0;
  try {
    return Response.json({ rows: await rowsOf(name, since) });
  } catch (e) {
    return Response.json({ error: (e as Error).message }, { status: 400 });
  }
}
