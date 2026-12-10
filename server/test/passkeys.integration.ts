import assert from "node:assert/strict";
import { createHash, randomUUID } from "node:crypto";
import { test } from "node:test";
import express from "express";
import { Pool } from "pg";
import { migrate } from "../src/db/migrate";
import { createAuthRouter } from "../src/auth";
import { errorHandler } from "../src/middleware/errorHandler";

const connectionString = process.env.TEST_DATABASE_URL;
if (!connectionString) throw new Error("TEST_DATABASE_URL must point to a disposable PostgreSQL database");
const hash = (value: string) => createHash("sha256").update(value).digest("hex");

test("an account can list and remove its passkeys, but never the last one", async t => {
  const admin = new Pool({ connectionString });
  const schema = `audit_${randomUUID().replaceAll("-", "")}`;
  await admin.query(`CREATE SCHEMA ${schema}`);
  const pool = new Pool({ connectionString, options: `-c search_path=${schema}` });
  const app = express(); app.use(express.json());
  app.use("/api", createAuthRouter(pool)); app.use(errorHandler);
  const server = app.listen(0, "127.0.0.1");
  await new Promise<void>(resolve => server.once("listening", resolve));
  const base = `http://127.0.0.1:${(server.address() as any).port}/api`;
  const call = (cookie: string) => async (path: string, method = "GET", body?: unknown) => {
    const headers: Record<string, string> = { cookie, host: "127.0.0.1" };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const res = await fetch(base + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
    return { status: res.status, data: await res.json().catch(() => null) as any };
  };
  /** A signed-in account with the given passkeys (registration itself is covered by the auth tests). */
  async function account(email: string, passkeys: { id: string; label?: string }[]) {
    const id = randomUUID(), token = randomUUID();
    await pool.query("INSERT INTO owners(id, email) VALUES($1, $2)", [id, email]);
    for (const key of passkeys) await pool.query("INSERT INTO webauthn_credentials(id, owner_id, public_key, label) VALUES($1, $2, '{}', $3)", [key.id, id, key.label ?? null]);
    await pool.query("INSERT INTO sessions(token_hash, owner_id, expires_at) VALUES($1, $2, now() + interval '1 day')", [hash(token), id]);
    return call(`pf_session=${token}`);
  }
  try {
    await migrate(pool); await migrate(pool);
    const me = await account("me@example.com", [{ id: "laptop-key", label: "Chrome · macOS" }, { id: "phone-key", label: "Safari · iPhone" }]);
    const other = await account("other@example.com", [{ id: "other-key" }]);

    await t.test("lists only the account's own passkeys, oldest first", async () => {
      const { data } = await me("/auth/passkeys");
      assert.deepEqual(data.passkeys.map((p: any) => [p.id, p.label, p.lastUsedAt]), [["laptop-key", "Chrome · macOS", null], ["phone-key", "Safari · iPhone", null]]);
      assert.deepEqual((await other("/auth/passkeys")).data.passkeys.map((p: any) => [p.id, p.label]), [["other-key", ""]]);
      assert.equal((await call("")("/auth/passkeys")).status, 401);
    });

    await t.test("adding another passkey excludes the ones already on the account", async () => {
      const { status, data } = await me("/auth/register/options", "POST", { email: "me@example.com" });
      assert.equal(status, 200);
      assert.deepEqual(data.excludeCredentials.map((c: any) => c.id).sort(), ["laptop-key", "phone-key"]);
      assert.equal((await me("/auth/register/options", "POST", { email: "other@example.com" })).status, 409);
    });

    await t.test("removes a passkey, refuses someone else's and the last one", async () => {
      assert.equal((await me("/auth/passkeys/other-key", "DELETE")).status, 404);
      assert.equal((await call("")("/auth/passkeys/laptop-key", "DELETE")).status, 401);
      assert.equal((await me("/auth/passkeys/laptop-key", "DELETE")).status, 204);
      const last = await me("/auth/passkeys/phone-key", "DELETE");
      assert.deepEqual([last.status, last.data.error.code], [409, "LAST_PASSKEY"]);
      assert.deepEqual((await me("/auth/passkeys")).data.passkeys.map((p: any) => p.id), ["phone-key"]);
      assert.equal((await other("/auth/passkeys/other-key", "DELETE")).status, 409);
    });

    await t.test("two removals at once still leave one passkey", async () => {
      const racer = await account("race@example.com", [{ id: "a" }, { id: "b" }]);
      const results = await Promise.all([racer("/auth/passkeys/a", "DELETE"), racer("/auth/passkeys/b", "DELETE")]);
      assert.deepEqual(results.map(r => r.status).sort(), [204, 409]);
      assert.equal((await racer("/auth/passkeys")).data.passkeys.length, 1);
    });
  } finally {
    server.close();
    await pool.end();
    await admin.query(`DROP SCHEMA ${schema} CASCADE`);
    await admin.end();
  }
});
