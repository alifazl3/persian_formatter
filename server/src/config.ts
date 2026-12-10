import fs from "fs";
import path from "path";

/** Fully-typed runtime configuration, read once from the environment. */
export interface Config {
  readonly port: number;
  readonly databaseUrl: string;
  /** Directory containing index.html (and any other static assets). */
  readonly publicDir: string;
  /** Maximum length (in characters) of a shared document. */
  readonly maxContentLength: number;
  /** Token guarding GET /api/reports; empty disables the endpoint. */
  readonly adminToken: string;
  /** Accounts (by email, lower case) that see and can use the admin dashboard. */
  readonly adminEmails: readonly string[];
  /** The release shown in the page corner: APP_VERSION, else the VERSION file beside index.html. */
  readonly version: string;
}

function readVersion(publicDir: string): string {
  if (process.env.APP_VERSION) return process.env.APP_VERSION.trim();
  try { return fs.readFileSync(path.join(publicDir, "VERSION"), "utf8").trim(); } catch { return ""; }
}

function requireEnv(name: string, fallback?: string): string {
  const value = process.env[name] ?? fallback;
  if (value === undefined || value === "") {
    throw new Error(`Missing required environment variable: ${name}`);
  }
  return value;
}

function numberEnv(name: string, fallback: number): number {
  const raw = process.env[name];
  if (raw === undefined || raw === "") return fallback;
  const parsed = Number(raw);
  if (!Number.isFinite(parsed)) {
    throw new Error(`Environment variable ${name} must be a number, got: ${raw}`);
  }
  return parsed;
}

const publicDir = process.env.PUBLIC_DIR ?? path.resolve(__dirname, "..", "..");

export const config: Config = {
  port: numberEnv("PORT", 3000),
  databaseUrl: requireEnv(
    "DATABASE_URL",
    "postgres://postgres:mysecretpassword@localhost:5432/persian_formatter"
  ),
  // In dev the compiled file lives at server/dist/config.js, so ../../ is the
  // repo root where index.html sits. In Docker this is overridden via PUBLIC_DIR.
  publicDir,
  maxContentLength: numberEnv("MAX_CONTENT_LENGTH", 200_000),
  adminToken: process.env.ADMIN_TOKEN ?? "",
  // Comma-separated; ADMIN_EMAILS="" turns the dashboard off.
  adminEmails: (process.env.ADMIN_EMAILS ?? "fazlolahiali@gmail.com")
    .split(",").map(email => email.trim().toLowerCase()).filter(Boolean),
  version: readVersion(publicDir),
};
