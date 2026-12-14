import { randomBytes } from "node:crypto";
import { and, eq, inArray, isNotNull, sql } from "drizzle-orm";
import { authorised, db, hash } from "@/lib/db";
import { approvals, approvers } from "@/lib/schema";
import { writeVote } from "@/lib/tables";

const deny = () => Response.json({ error: "Wrong API key" }, { status: 401 });
const bad = () => Response.json({ error: "Bad request" }, { status: 400 });

// Register a request; returns one private link per approver.
export async function POST(req: Request) {
  if (!authorised(req)) return deny();
  const b = await req.json().catch(() => null);
  if (!b?.id || !Array.isArray(b.emails) || !b.emails.length) return bad();
  const base = (process.env.APP_URL || new URL(req.url).origin).replace(/\/$/, "");
  const row = {
    id: String(b.id), title: String(b.title ?? "Approval"), message: String(b.message ?? ""),
    tableName: String(b.table ?? ""), mode: String(b.mode ?? ""),
    due: b.due ? new Date(b.due) : null,
  };
  const links: Record<string, string> = {};
  await db().transaction(async (tx) => {
    await tx.insert(approvals).values(row).onConflictDoNothing();
    for (const email of b.emails.map(String)) {
      const token = randomBytes(24).toString("base64url");
      // A retry for the same person replaces the old token instead of making a second one.
      await tx.insert(approvers).values({ tokenHash: hash(token), approvalId: row.id, email })
        .onConflictDoUpdate({
          target: [approvers.approvalId, approvers.email],
          set: { tokenHash: sql`excluded.token_hash` },
        });
      links[email] = `${base}/a/${token}`;
    }
  });
  return Response.json({ links });
}

// The desktop app collects the answers: ?ids=ap_1,ap_2
export async function GET(req: Request) {
  if (!authorised(req)) return deny();
  const ids = (new URL(req.url).searchParams.get("ids") ?? "").split(",").filter(Boolean);
  if (!ids.length) return Response.json({ votes: [] });
  const votes = await db()
    .select({ id: approvers.approvalId, email: approvers.email, decision: approvers.decision, comment: approvers.comment })
    .from(approvers)
    .where(and(inArray(approvers.approvalId, ids), isNotNull(approvers.decision)))
    .orderBy(approvers.decidedAt);
  return Response.json({ votes });
}

// Close a request that is finished, so old links stop accepting answers.
export async function PATCH(req: Request) {
  if (!authorised(req)) return deny();
  const b = await req.json().catch(() => null);
  if (!b?.id || !b?.status) return bad();
  const id = String(b.id);
  await db().update(approvals).set({ status: String(b.status) }).where(eq(approvals.id, id));
  const [saved] = await db().select().from(approvals).where(eq(approvals.id, id));
  if (saved?.tableName) {
    await writeVote(saved.tableName, id, { status: String(b.status) });
  }
  return Response.json({ ok: true });
}
