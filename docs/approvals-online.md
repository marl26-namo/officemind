# Online approvals and the admin table (Next.js on Vercel)

Approvals can live in an online database. The project in `web/` is a Next.js app
with Drizzle and Postgres. The workflow admin defines the approval table, and the
web app makes it in the online database. After that OfficeMind only checks that
table; it does not change the schema.

## 1. Put the web project online

1. Make a Postgres database (Neon or Supabase).
2. Upload the `web` folder to Vercel.
3. Set `DATABASE_URL`, `API_KEY` (a long random text) and `APP_URL`.
4. Deploy. The build makes the `om_*` tables.

## 2. Define the approval table in OfficeMind

1. Add a **Database** step to the workflow and type the Vercel address
   (`https://your-app.vercel.app`) and the same API key.
2. Open **Approvals** and find the **Online database** card.
3. Change the table name and the columns if you need to. The default is
   `officemind_approvals` with the approval columns.
   Types: `text`, `number`, `integer`, `boolean`, `date`, `json`.
4. Press **Push table**. The web API makes the table with its schema.

The definition is saved in `settings/approval_schema.json`.

## 3. How one approval moves

1. The workflow waits for approval and emails each approver their own link.
2. The web API keeps the request (`om_approvals`) and one token per approver
   (`om_approvers`).
3. The app writes the approval row into the admin table (`POST
   /api/tables/{name}/rows`).
4. The approver presses **Approve** or **Reject** on the Vercel page. The page
   writes the vote, and it copies `status`, `decided_by`, `decided_at` and
   `comment` into the admin table.
5. **Sync online** reads the votes and the rows back. The app saves each decision
   in the project and writes a copy to `settings/approvals_offline.sqlite`, so the
   project works with no network.

## Routes of the web API

| Method | Path | What it does |
| --- | --- | --- |
| GET | `/api/health` | Says the service and the database are awake |
| POST | `/api/approvals` | Adds a request, returns one private link per approver |
| GET | `/api/approvals?ids=a,b` | Returns the votes of these requests |
| PATCH | `/api/approvals` | Closes a request |
| POST | `/api/tables` | Makes the admin table with its schema |
| GET | `/api/tables` | Lists the tables |
| GET | `/api/tables/{name}` | Checks one table and its columns |
| POST | `/api/tables/{name}/rows` | Writes one row or many rows |
| GET | `/api/tables/{name}/rows?since=0` | Reads the rows |

Every `/api` route needs `Authorization: Bearer <API_KEY>`.

## Code

- `web/lib/tables.ts` - the table definition, the schema check, rows and votes;
- `app/services/approval_schema.py` - the definition in the app, push and check;
- `app/services/approval_online.py` - the client; an address is online only when
  it starts with `https://`;
- `app/services/approval_sync.py` - push the waiting approvals, pull the rows,
  keep the local log.
