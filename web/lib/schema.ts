import { pgTable, text, timestamp, index, uniqueIndex } from "drizzle-orm/pg-core";

export const approvals = pgTable("om_approvals", {
  id: text("id").primaryKey(),
  title: text("title").notNull(),
  message: text("message").notNull().default(""),
  status: text("status").notNull().default("pending"),
  mode: text("mode").notNull().default(""),
  tableName: text("table_name").notNull().default(""),
  due: timestamp("due", { withTimezone: true }),
});

export const approvers = pgTable("om_approvers", {
  tokenHash: text("token_hash").primaryKey(),
  approvalId: text("approval_id").notNull().references(() => approvals.id, { onDelete: "cascade" }),
  email: text("email").notNull(),
  decision: text("decision"),
  comment: text("comment").notNull().default(""),
  decidedAt: timestamp("decided_at", { withTimezone: true }),
}, (t) => [
  index("om_approvers_approval_idx").on(t.approvalId),
  uniqueIndex("om_approvers_email_idx").on(t.approvalId, t.email),
]);
