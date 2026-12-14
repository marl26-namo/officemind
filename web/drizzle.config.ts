import { defineConfig } from "drizzle-kit";
try { process.loadEnvFile(".env"); } catch {}
export default defineConfig({
  dialect: "postgresql",
  schema: "./lib/schema.ts",
  tablesFilter: ["om_*"], // never touch other tables in a shared database
  dbCredentials: { url: process.env.DATABASE_URL! },
});
