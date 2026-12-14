import { dbClient } from "./db";

// The workflow admin defines these tables from the desktop app; the app then only
// checks them here. No other table in the database is touched.

export const TYPES = ["text", "number", "integer", "boolean", "date", "json"] as const;
export type ColumnType = (typeof TYPES)[number];
export type Column = { name: string; type: ColumnType };
export type TableDef = { name: string; key: string; columns: Column[] };

const NAME = /^[A-Za-z_][A-Za-z0-9_]{0,62}$/;
const sqlType = (t: ColumnType) =>
  ({ text: "text", number: "double precision", integer: "bigint",
     boolean: "boolean", date: "timestamptz", json: "jsonb" } as Record<ColumnType, string>)[t];

export function readDef(body: unknown): TableDef {
  const b = (body ?? {}) as Partial<TableDef>;
  if (!b.name || !NAME.test(b.name)) {
    throw new Error("Use letters, numbers and underscores in the table name.");
  }
  const key = b.key ? String(b.key) : "id";
  if (!NAME.test(key)) {
    throw new Error("Use letters, numbers and underscores in the key column.");
  }
  const columns: Column[] = (Array.isArray(b.columns) ? b.columns : []).map((c) => ({
    name: String((c as Column)?.name ?? ""),
    type: String((c as Column)?.type ?? "text") as ColumnType,
  }));
  for (const c of columns) {
    if (!NAME.test(c.name)) throw new Error(`Bad column name: ${c.name}`);
    if (!TYPES.includes(c.type)) {
      throw new Error(`Bad type for ${c.name}. Use: ${TYPES.join(", ")}.`);
    }
  }
  if (!columns.some((c) => c.name === key)) columns.unshift({ name: key, type: "text" });
  return { name: String(b.name), key, columns };
}

export async function describe(name: string): Promise<string[] | null> {
  if (!NAME.test(name)) return null;
  const sql = dbClient();
  const found = await sql`select column_name from information_schema.columns
    where table_schema = current_schema() and table_name = ${name}
    order by ordinal_position`;
  return found.length ? found.map((r) => String(r.column_name)) : null;
}

// Make the table the admin asked for, or say what differs in the online one.
export async function ensureTable(def: TableDef) {
  const have = await describe(def.name);
  const sql = dbClient();
  if (have) {
    const wanted = def.columns.map((c) => c.name);
    const missing = wanted.filter((n) => !have.includes(n));
    const extra = have.filter(
      (n) => !wanted.includes(n) && !["_row_id", "_updated"].includes(n));
    if (missing.length) {
      throw new Error(`The online table "${def.name}" has no ${missing.join(", ")}.`);
    }
    return { name: def.name, created: false, columns: have, missing, extra };
  }
  const cols = def.columns.map((c) => `"${c.name}" ${sqlType(c.type)}`);
  await sql.unsafe(`CREATE TABLE IF NOT EXISTS "${def.name}" (
  "_row_id" bigserial primary key,
  ${cols.join(",\n  ")},
  "_updated" timestamptz not null default now()
)`);
  await sql.unsafe(`CREATE UNIQUE INDEX IF NOT EXISTS "${def.name}_key" ON "${def.name}" ("${def.key}")`);
  return { name: def.name, created: true, columns: def.columns.map((c) => c.name),
           missing: [], extra: [] };
}

export async function tableNames(): Promise<string[]> {
  const sql = dbClient();
  const rows = await sql`select table_name from information_schema.tables
    where table_schema = current_schema() and table_name not like 'om!_%' escape '!'
    order by table_name`;
  return rows.map((r) => String(r.table_name));
}

// Insert or update one row; the key column decides which.
export async function putRow(name: string, def: TableDef, data: Record<string, unknown>) {
  const have = (await describe(name)) ?? [];
  if (!have.length) {
    throw new Error(`The online table "${name}" does not exist. Push the table first.`);
  }
  const key = def.key;
  const value = String(data[key] ?? "").trim();
  if (!value) throw new Error(`The row has no ${key}.`);
  const columns = Object.keys(data).filter((k) => have.includes(k));
  const values = columns.map((k) => {
    const v = data[k];
    if (v === null || v === undefined) return null;
    const type = def.columns.find((c) => c.name === k)?.type ?? "text";
    if (type === "json") return typeof v === "string" ? v : JSON.stringify(v);
    if (type === "number" || type === "integer") return Number(v);
    if (type === "boolean") return v === true || v === "true";
    if (type === "date") return v ? new Date(String(v)) : null;
    return typeof v === "string" ? v : JSON.stringify(v);
  });
  const updates = columns.filter((c) => c !== key)
    .map((c) => `"${c}" = excluded."${c}"`).join(", ") || `"${key}" = excluded."${key}"`;
  const sql = dbClient();
  await sql.unsafe(
    `insert into "${name}" (${columns.map((c) => `"${c}"`).join(", ")})
     values (${columns.map((_c, i) => `$${i + 1}`).join(", ")})
     on conflict ("${key}") do update set ${updates}`,
    values as never[]);
}

export async function rowsOf(name: string, since = 0) {
  if (!NAME.test(name)) throw new Error("Bad table name.");
  const have = await describe(name);
  if (!have || !have.includes("_row_id")) {
    throw new Error(`The online table "${name}" does not exist.`);
  }
  const sql = dbClient();
  const rows = await sql.unsafe(
    `select * from "${name}" where "_row_id" > $1 order by "_row_id"`,
    [Math.max(0, Number(since) || 0)]);
  return rows.map((r) => ({
    row_id: Number(r._row_id),
    data: Object.fromEntries(Object.entries(r)
      .filter(([k]) => k !== "_row_id")
      .map(([k, v]) => [k, v === null ? "" : String(v)])),
  }));
}

// A vote arrives here: write the new answer into the admin table too.
export async function writeVote(name: string, id: string, values: Record<string, string>) {
  if (!NAME.test(name)) return;
  const have = (await describe(name)) ?? [];
  if (!have.includes("id")) return;
  const cols = Object.keys(values).filter((k) => have.includes(k));
  if (!cols.length) return;
  const sql = dbClient();
  const sets = cols.map((c, i) => `"${c}" = $${i + 1}`);
  if (have.includes("_updated")) sets.push(`"_updated" = now()`);
  await sql.unsafe(
    `update "${name}" set ${sets.join(", ")} where "id" = $${cols.length + 1}`,
    [...cols.map((c) => values[c]), String(id)] as never[]);
}
