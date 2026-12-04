/**
 * A fleet of boat sandboxes, each its own 1Claw agent — then fire one and watch only its token die.
 *
 *     npx tsx examples/03-fleet.ts
 *
 * Starts sandboxes in parallel, each its own identity with no model key; then offboards one: its token answers 401
 * while the rest answer 200. Two keeps it inside the boat free trial's 2-concurrent cap; raise it on a paid plan.
 */
import { API, reportConfigErrorsPlainly } from "../src/config.js";
import { banner, colour } from "../src/brand.js";
import { OneClaw, type Sandbox } from "../src/index.js";

reportConfigErrorsPlainly();

const c = colour();
const TOPICS = ["sandboxed agents", "short-lived credentials"];

const PROBE = `
import json, os, re, oneclaw_sandbox as oc
topic = open("topic.txt").read().strip()
keys = sorted(k for k in os.environ
              if re.search(r'OPENROUTER|OPENAI|ANTHROPIC|GEMINI|GOOGLE|_API_KEY|SECRET|PASSWORD', k, re.I)
              and os.environ[k] and not oc.is_placeholder(os.environ[k]))  # a boat placeholder is not a key
reply = oc.chat("In 8 words or fewer, give one upside of " + topic + ".", max_tokens=200, reasoning_effort="off").strip()
print("RESULT " + json.dumps({"provider_keys": keys, "reply": reply}))
`;

const lastLine = (text: string) => text.trim().split("\n").pop() || "no output";

async function statusFromOutside(token: string): Promise<number> {
  const r = await fetch(`${API}/v1/shroud/inspect-content`, {
    method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` }, body: '{"content":"hello"}',
  });
  return r.status;
}

console.log(banner("example · a fleet of agents, one identity each"));
const oc = OneClaw.fromEnv();
const crew: Sandbox[] = [];
try {
  const settled = await Promise.allSettled( // wait for every start, so a failure in one cannot leave another untracked
    TOPICS.map(async (topic) => {
      const sbx = await oc.start({ ttlSeconds: 300 }); // started one at a time is fine; the two run concurrently after
      crew.push(sbx); // track it the moment it exists, so a later failure still cleans it up
      await sbx.write("topic.txt", topic);
      await sbx.write("probe.py", PROBE);
      const r = await sbx.run("python3 probe.py", { timeout: 300 });
      let result: { provider_keys?: string[]; reply?: string } = {};
      for (const line of r.stdout.split("\n")) if (line.startsWith("RESULT ")) result = JSON.parse(line.slice(7));
      if (result.reply === undefined) throw new Error(`probe.py failed in the sandbox (exit ${r.exitCode}): ${lastLine(r.stderr || r.stdout)}`);
      if (!result.reply) throw new Error("the model call returned no text");
      if (result.provider_keys?.length) throw new Error(`${sbx.oneclaw.name} holds real key values in: ${result.provider_keys.join(", ")}`);
      return { sbx, result };
    }),
  );
  const failed = settled.find((s) => s.status === "rejected");
  if (failed) throw failed.reason;
  const done = settled.map((s) => (s as PromiseFulfilledResult<{ sbx: Sandbox; result: { provider_keys?: string[]; reply?: string } }>).value);
  console.log(`  ${c.bold("the fleet")}`);
  for (const { sbx, result } of done) {
    const keys = result.provider_keys ?? [];
    const mark = keys.length ? c.redBold(keys.join(", ")) : c.green("no keys");
    console.log(`  ${c.dim("·")} ${sbx.oneclaw.name} ${c.dim("(")}${mark}${c.dim(")")} ${result.reply}`);
  }
  if (crew.length > 1) {
    const [fired, kept] = crew;
    console.log(`\n  ${c.bold("offboarding")} ${c.dim("(revocation is per identity)")}`);
    await oc.stop(fired);
    crew.splice(crew.indexOf(fired), 1);
    const gone = await statusFromOutside(fired.oneclaw.token);
    const alive = await statusFromOutside(kept.oneclaw.token);
    if (gone !== 401 && gone !== 403) throw new Error(`${fired.oneclaw.name} was offboarded, but its token answered ${gone}`);
    if (alive !== 200) throw new Error(`${kept.oneclaw.name} was not offboarded, but its token answered ${alive}`);
    console.log(`  ${c.dim("fired")} ${fired.oneclaw.name}: token now answers ${c.redBold(String(gone))} ${c.dim("(revoked)")}`);
    console.log(`  ${c.dim("still employed")} ${kept.oneclaw.name}: token answers ${c.green(String(alive))}`);
  }
} finally {
  for (const sbx of crew) await oc.stop(sbx);
}
