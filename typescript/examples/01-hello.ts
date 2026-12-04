/**
 * The hello world: one boat sandbox that holds no model key, acting as its own 1Claw agent.
 *
 *     npx tsx examples/01-hello.ts
 *
 *   - the sandbox has no real model-provider key: a short-lived, scoped 1Claw token, and boat's proxy placeholder
 *   - a model call from inside the sandbox goes through boat's AI proxy (which holds the provider key)
 *   - deleting the sandbox's 1Claw agent revokes that token: it answers 200 before, 401 after
 */
import { API, reportConfigErrorsPlainly } from "../src/config.js";
import { banner, colour } from "../src/brand.js";
import { OneClaw } from "../src/index.js";

reportConfigErrorsPlainly();

const c = colour();

const INSIDE = `
import json, os, re, oneclaw_sandbox as oc
named = sorted(k for k in os.environ
               if re.search(r'OPENROUTER|OPENAI|ANTHROPIC|GEMINI|GOOGLE|_API_KEY|SECRET|PASSWORD', k, re.I)
               and os.environ[k])
provider_keys = [k for k in named if not oc.is_placeholder(os.environ[k])]  # real values; a boat placeholder is not a key
placeholders = [k for k in named if oc.is_placeholder(os.environ[k])]
reply = oc.chat("Reply with one short, cheerful sentence about sandboxed AI agents.", max_tokens=400, reasoning_effort="off").strip()
print("RESULT " + json.dumps({"provider_keys": provider_keys, "placeholders": placeholders,
                              "has_token": bool(os.environ.get("ONECLAW_TOKEN")), "reply": reply}))
`;

const lastLine = (text: string) => text.trim().split("\n").pop() || "no output";

async function statusFromOutside(token: string): Promise<number> {
  const r = await fetch(`${API}/v1/shroud/inspect-content`, {
    method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` }, body: '{"content":"hello"}',
  });
  return r.status;
}

console.log(banner("example · hello world — a sandbox with no keys"));
const oc = OneClaw.fromEnv();
const sbx = await oc.start({ ttlSeconds: 300 });
try {
  console.log(`  ${c.dim("sandbox")} ${sbx.id} ${c.dim("· 1Claw agent")} ${sbx.oneclaw.name}`);
  await sbx.write("hello_probe.py", INSIDE);
  const r = await sbx.run("python3 hello_probe.py", { timeout: 300 });
  let result: { provider_keys?: string[]; placeholders?: string[]; has_token?: boolean; reply?: string } = {};
  for (const line of r.stdout.split("\n")) if (line.startsWith("RESULT ")) result = JSON.parse(line.slice(7));
  if (result.reply === undefined) throw new Error(`hello_probe.py failed in the sandbox (exit ${r.exitCode}): ${lastLine(r.stderr || r.stdout)}`);
  if (!result.reply) throw new Error("the model call returned no text");
  const keys = result.provider_keys ?? [];
  if (keys.length) throw new Error(`the sandbox holds real key values in: ${keys.join(", ")}`);
  if (!result.has_token) throw new Error("ONECLAW_TOKEN is not set in the sandbox");
  console.log(`  ${c.green("✓")} real provider keys in the sandbox: ${c.green("none")}`);
  console.log(`  ${c.green("✓")} what it holds instead: ${c.cyan(["ONECLAW_TOKEN", ...(result.placeholders ?? [])].join(", "))} ${c.dim("(a scoped 1Claw agent token; boat proxy placeholders)")}`);
  console.log(`  ${c.green("✓")} model reply via boat's AI proxy: ${result.reply}`);
  console.log(`\n  ${c.bold("revocation")} ${c.dim("(the token is the identity)")}`);
  const before = await statusFromOutside(sbx.oneclaw.token);
  if (before !== 200) throw new Error(`the token should answer 200 while its agent exists; it answered ${before}`);
  console.log(`  while employed, the token answers ${c.green(String(before))}`);
} finally {
  await oc.stop(sbx);
}
const after = await statusFromOutside(sbx.oneclaw.token);
if (after !== 401 && after !== 403) throw new Error(`the token should be refused after offboarding; it answered ${after}`);
console.log(`  after offboarding, the same token answers ${c.redBold(String(after))} ${c.dim("(revoked)")}`);
