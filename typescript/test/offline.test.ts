// Offline tests: no boat, no 1Claw, no network. Run with `npm test`.
import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { banner } from "../src/brand.js";
import { ConfigError, dotenvValue, settingsFromEnv } from "../src/config.js";
import { createIdentity, OneClawError, revokeIdentity, type OneclawHttp, type SandboxIdentity } from "../src/identity.js";

test("settingsFromEnv requires BOAT_API_KEY", () => {
  const empty = join(mkdtempSync(join(tmpdir(), "boc-")), ".env");
  writeFileSync(empty, "# nothing here\n");
  const saved = process.env.BOAT_API_KEY;
  delete process.env.BOAT_API_KEY;
  try {
    assert.throws(() => settingsFromEnv({ envFile: empty }), (e) => e instanceof ConfigError && /BOAT_API_KEY/.test(e.message));
  } finally {
    if (saved !== undefined) process.env.BOAT_API_KEY = saved;
  }
});

test("createIdentity rolls back the child when a later step fails", async () => {
  const deleted: string[] = [];
  const client: OneclawHttp = {
    http: {
      async request(method: string, path: string) {
        if (method === "POST" && path.endsWith("/children")) return { data: { agent: { id: "child-1" }, api_key: "k" } as any, error: null };
        if (method === "PATCH") return { data: {} as any, error: null };
        if (method === "POST" && path.includes("/policies")) return { data: null, error: { message: "denied" }, meta: { status: 403 } };
        if (method === "DELETE") { deleted.push(path); return { data: {} as any, error: null }; }
        return { data: {} as any, error: null };
      },
    },
  };
  await assert.rejects(() => createIdentity(client, "parent", "vault"), OneClawError);
  assert.ok(deleted.some((p) => p.includes("child-1")), "the child agent it created should be deleted");
});

test("banner renders and says 'for boat'", () => {
  const out = banner("test", 80);
  assert.match(out, /for /);
  assert.match(out, /boat/);
  assert.match(out, /1CLAW|█/);
});

test("an inline comment in .env does not leak into the value (ONECLAW_BILLING=token   # note)", () => {
  assert.equal(dotenvValue("token   # set when the parent/vault were created with 1Claw token billing"), "token");
  assert.equal(dotenvValue("'a # b'"), "a # b");
  assert.equal(dotenvValue("abc#def"), "abc#def");
});

test("tokenBilling is read from ONECLAW_BILLING even with an inline comment", () => {
  const env = join(mkdtempSync(join(tmpdir(), "boc-")), ".env");
  writeFileSync(env, "BOAT_API_KEY=b\nONECLAW_API_KEY=1ck_x\nONECLAW_PARENT_AGENT_ID=p\nONECLAW_VAULT_ID=v\nONECLAW_BILLING=token   # note\n");
  const keys = ["BOAT_API_KEY", "ONECLAW_API_KEY", "ONECLAW_PARENT_AGENT_ID", "ONECLAW_VAULT_ID", "ONECLAW_BILLING"];
  const saved = Object.fromEntries(keys.map((k) => [k, process.env[k]]));
  keys.forEach((k) => delete process.env[k]);
  try {
    assert.equal(settingsFromEnv({ envFile: env }).tokenBilling, true);
  } finally {
    keys.forEach((k) => (saved[k] === undefined ? delete process.env[k] : (process.env[k] = saved[k])));
  }
});

test("createIdentity grants no vault paths under token billing", async () => {
  const calls: string[] = [];
  const client: OneclawHttp = {
    http: {
      async request(method: string, path: string) {
        calls.push(`${method} ${path}`);
        if (path.endsWith("/children")) return { data: { agent: { id: "child-1" }, api_key: "k" } as any, error: null };
        return { data: {} as any, error: null };
      },
    },
  };
  const realFetch = globalThis.fetch;
  const payload = Buffer.from(JSON.stringify({ exp: Date.now() / 1000 + 900 })).toString("base64url");
  globalThis.fetch = (async () => new Response(JSON.stringify({ access_token: `x.${payload}.y` }))) as typeof fetch;
  try {
    const id = await createIdentity(client, "parent", "vault", { secretPaths: [] });
    assert.deepEqual(id.policyIds, []);
    assert.ok(!calls.some((c) => c.includes("/policies")), "no vault policy may be created");
  } finally {
    globalThis.fetch = realFetch;
  }
});

test("revokeIdentity throws when 1Claw refuses the delete, but treats 404 as gone", async () => {
  const identity: SandboxIdentity = { agentId: "a", name: "n", vaultId: "v", token: "t", apiKey: "k", expiresAt: 0, policyIds: ["p1"] };
  const deleted: string[] = [];
  const failing = (status: number): OneclawHttp => ({
    http: {
      async request(_m: string, path: string) {
        deleted.push(path);
        return path.includes("/agents/") ? { data: null, error: { message: "nope" }, meta: { status } } : { data: {} as any, error: null };
      },
    },
  });
  await assert.rejects(() => revokeIdentity(failing(500), identity), OneClawError);
  assert.ok(deleted.some((p) => p.includes("/policies/p1")), "the remaining steps still run");
  await revokeIdentity(failing(404), identity);
});
