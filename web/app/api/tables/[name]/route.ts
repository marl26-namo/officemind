import { authorised } from "@/lib/db";
import { describe } from "@/lib/tables";

export const dynamic = "force-dynamic";

// OfficeMind only checks here: is the table the admin pushed online?
export async function GET(req: Request, { params }: { params: Promise<{ name: string }> }) {
  if (!authorised(req)) return Response.json({ error: "Wrong API key" }, { status: 401 });
  const { name } = await params;
  const columns = await describe(name);
  if (!columns) return Response.json({ exists: false, name, columns: [] });
  const wanted = (new URL(req.url).searchParams.get("columns") ?? "")
    .split(",").map((s) => s.trim()).filter(Boolean);
  return Response.json({
    exists: true,
    name,
    columns,
    missing: wanted.filter((c) => !columns.includes(c)),
  });
}
