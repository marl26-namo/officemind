import { sql } from "drizzle-orm";
import { authorised, db } from "@/lib/db";
import { approvals } from "@/lib/schema";

export const dynamic = "force-dynamic";

export async function GET(req: Request) {
  if (!authorised(req)) return Response.json({ error: "Wrong API key" }, { status: 401 });
  try {
    await db().select({ n: sql`count(*)` }).from(approvals);
    return Response.json({ ok: true });
  } catch (e) {
    console.error(e);
    return Response.json({ ok: false, error: "Database not reachable or tables missing" }, { status: 503 });
  }
}
