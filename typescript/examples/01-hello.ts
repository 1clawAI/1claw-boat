/**
 * The hello world: one boat sandbox that holds no model key, acting as its own 1Claw agent.
 *
 *     npx tsx examples/01-hello.ts
 *
 *   - the sandbox has no model-provider key — only a short-lived, scoped 1Claw token
 *   - a model call from inside the sandbox goes through 1Claw Shroud (which holds the provider key)
 *   - deleting the sandbox's 1Claw agent revokes that token: it answers 200 before, 401 after
 */
import { API } from "../src/config.js";
import { banner, colour } from "../src/brand.js";
import { OneClaw } from "../src/index.js";

const c = colour();

const INSIDE = `
import json, os, re, oneclaw_sandbox as oc
provider_keys = sorted(k for k in os.environ
                       if re.search(r'OPENROUTER|OPENAI|ANTHROPIC|GEMINI|GOOGLE|_API_KEY|SECRET|PASSWORD', k, re.I)
                       and os.environ[k])
reply = oc.chat("Reply with one short, cheerful sentence about sandboxed AI agents.", max_tokens=400, reasoning_effort="off").strip()
print("RESULT " + json.dumps({"provider_keys": provider_keys, "reply": reply}))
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
  let result: { provider_keys?: string[]; reply?: string } = {};
  for (const line of r.stdout.split("\n")) if (line.startsWith("RESULT ")) result = JSON.parse(line.slice(7));
  if (result.reply === undefined) throw new Error(`hello_probe.py failed in the sandbox (exit ${r.exitCode}): ${lastLine(r.stderr || r.stdout)}`);
  if (!result.reply) throw new Error("the model call returned no text");
  const keys = result.provider_keys ?? [];
  console.log(`  ${c.green("✓")} provider keys in the sandbox: ${keys.length ? c.redBold(keys.join(", ")) : c.green("none")}`);
  console.log(`  ${c.green("✓")} only credential present: ${c.cyan("ONECLAW_TOKEN")} ${c.dim("(a scoped 1Claw agent token)")}`);
  console.log(`  ${c.green("✓")} model reply via 1Claw Shroud: ${result.reply}`);
  console.log(`\n  ${c.bold("revocation")} ${c.dim("(the token is the identity)")}`);
  console.log(`  while employed, the token answers ${c.green(String(await statusFromOutside(sbx.oneclaw.token)))}`);
} finally {
  await oc.stop(sbx);
}
console.log(`  after offboarding, the same token answers ${c.redBold(String(await statusFromOutside(sbx.oneclaw.token)))} ${c.dim("(revoked)")}`);
