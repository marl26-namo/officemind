import { and, eq, isNull } from "drizzle-orm";
import { revalidatePath } from "next/cache";
import { db, hash } from "@/lib/db";
import { approvals, approvers } from "@/lib/schema";
import { writeVote } from "@/lib/tables";

export const dynamic = "force-dynamic";

async function find(token: string) {
  const [row] = await db().select().from(approvers)
    .innerJoin(approvals, eq(approvals.id, approvers.approvalId))
    .where(eq(approvers.tokenHash, hash(token)));
  return row;
}
const open = (r: Awaited<ReturnType<typeof find>>) =>
  r.om_approvals.status === "pending" && !r.om_approvers.decision &&
  (!r.om_approvals.due || r.om_approvals.due > new Date());

// Only a button press (POST) decides. Mail scanners that open links change nothing.
async function decide(token: string, form: FormData) {
  "use server";
  const decision = form.get("decision");
  const comment = String(form.get("comment") ?? "").slice(0, 1000);
  const row = await find(token);
  if (!row || !open(row) || (decision !== "approve" && decision !== "reject")) return;
  // Only the first press counts; a second press or a direct call cannot change it.
  const [saved] = await db().update(approvers)
    .set({ decision, comment, decidedAt: new Date() })
    .where(and(eq(approvers.tokenHash, hash(token)), isNull(approvers.decision)))
    .returning();
  if (!saved) return;

  // The table the admin pushed is the online record, so write this answer there.
  const answers = await db().select().from(approvers)
    .where(eq(approvers.approvalId, row.om_approvals.id));
  const waiting = answers.filter((a) => !a.decision).length;
  const mode = row.om_approvals.mode;
  let status = row.om_approvals.status;
  if (mode === "Any one approver") {
    // One answer is enough: a rejection closes the request too.
    status = decision === "approve" ? "approved" : "rejected";
  } else if (!waiting) {
    status = answers.every((a) => a.decision === "approve") ? "approved" : "rejected";
  }
  if (status !== row.om_approvals.status) {
    await db().update(approvals).set({ status })
      .where(eq(approvals.id, row.om_approvals.id));
  }
  if (row.om_approvals.tableName) {
    await writeVote(row.om_approvals.tableName, row.om_approvals.id, {
      status, decided_by: row.om_approvers.email, decided_at: new Date().toISOString(),
      comment,
    });
  }
  revalidatePath(`/a/${token}`);
}

const button = (bg: string) => ({ background: bg, color: "#fff", border: 0, borderRadius: 8, padding: "12px 22px", marginRight: 10, fontSize: 15 });

export default async function Page({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  const row = await find(token);
  if (!row) return <p>This link is not valid. Ask the workflow owner for a new email.</p>;
  const { om_approvals: a, om_approvers: me } = row;
  return (
    <>
      <h2>{a.title}</h2>
      <p style={{ whiteSpace: "pre-wrap" }}>{a.message}</p>
      {me.decision ? (
        <p><b>Your answer ({me.decision}) is saved.</b></p>
      ) : !open(row) ? (
        <p><b>This request is closed or out of time.</b></p>
      ) : (
        <form action={decide.bind(null, token)}>
          <textarea name="comment" placeholder="Comment (optional)" rows={3} style={{ width: "100%", boxSizing: "border-box", marginBottom: 12 }} />
          <button name="decision" value="approve" style={button("#1a7f4b")}>Approve</button>
          <button name="decision" value="reject" style={button("#b3382f")}>Reject</button>
        </form>
      )}
      <p style={{ color: "#8a8f9c", fontSize: 12 }}>{me.email}</p>
    </>
  );
}
