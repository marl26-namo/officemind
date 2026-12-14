# OfficeMind online approvals

This Next.js app keeps the approvals of OfficeMind online: the request, one private
link per approver, the votes, and the approval table the workflow admin defines.

1. Create a Postgres database (Neon or Supabase).
2. Upload this `web` folder to Vercel. Add `DATABASE_URL`, `API_KEY` (a long
   random string) and `APP_URL`.
3. Deploy. The build creates the `om_*` tables.
4. In OfficeMind, add a **Database** step to the workflow with the Vercel address
   and the same API key.
5. On the **Approvals** page, set the table name and columns, then press **Push
   table**. This app makes that table in Postgres. After that OfficeMind only
   checks it.

Routes: `/api/health`, `/api/approvals` (POST, GET votes, PATCH close),
`/api/tables` (GET, POST), `/api/tables/{name}` (GET check),
`/api/tables/{name}/rows` (POST write, GET read) and the page `/a/{token}`.

Every `/api` route needs `Authorization: Bearer <API_KEY>`.
