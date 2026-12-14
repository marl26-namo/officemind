import { drizzle } from "drizzle-orm/postgres-js";
import postgres from "postgres";
import { createHash, timingSafeEqual } from "node:crypto";

type Client = ReturnType<typeof postgres>;

let cached: ReturnType<typeof drizzle> | undefined;
let client: Client | undefined;

export function dbClient() {
  if (!process.env.DATABASE_URL) throw new Error("DATABASE_URL is not set");
  // prepare:false works with pooled hosts (Neon, Supabase)
  client ??= postgres(process.env.DATABASE_URL, { prepare: false, max: 3 });
  return client;
}

export function db() {
  return (cached ??= drizzle(dbClient()));
}

export const hash = (s: string) => createHash("sha256").update(s).digest("hex");

export function authorised(req: Request) {
  const key = process.env.API_KEY;
  if (!key) return false;
  const sent = req.headers.get("authorization") ?? "";
  return timingSafeEqual(Buffer.from(hash(sent)), Buffer.from(hash(`Bearer ${key}`)));
}
