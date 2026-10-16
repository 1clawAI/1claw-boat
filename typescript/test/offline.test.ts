// Offline tests: no boat, no 1Claw, no network. Run with `npm test`.
import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { banner } from "../src/brand.js";
import { ConfigError, settingsFromEnv } from "../src/config.js";
import { createIdentity, OneClawError, type OneclawHttp } from "../src/identity.js";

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
