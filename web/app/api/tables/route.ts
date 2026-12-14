import { authorised } from "@/lib/db";
import { describe, ensureTable, readDef, tableNames } from "@/lib/tables";

const deny = () => Response.json({ error: "Wrong API key" }, { status: 401 });

export const dynamic = "force-dynamic";

// The tables the admin defined in OfficeMind, and whether they exist online.
export async function GET(req: Request) {
  if (!authorised(req)) return deny();
  const out = [];
  for (const name of await tableNames()) {
    out.push({ name, columns: await describe(name) });
  }
  return Response.json({ tables: out });
}

// The admin pushes a table definition from the desktop app; this makes it online.
export async function POST(req: Request) {
  if (!authorised(req)) return deny();
  let def;
  try {
    def = readDef(await req.json().catch(() => null));
  } catch (e) {
    return Response.json({ error: (e as Error).message }, { status: 400 });
  }
  try {
    const made = await ensureTable(def);
    return Response.json({ ok: true, key: def.key, ...made });
  } catch (e) {
    console.error(e);
    return Response.json({ error: (e as Error).message }, { status: 400 });
  }
}
