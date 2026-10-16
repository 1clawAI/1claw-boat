# boat-oneclaw (TypeScript)

Give every [boat.dev](https://boat.dev) sandbox its own [1Claw](https://1claw.co) identity, and no model keys.

```ts
import { OneClaw } from "boat-oneclaw";

const oc = OneClaw.fromEnv();
await oc.withSandbox(async (sbx) => {
  const r = await sbx.run("python3 -c 'import oneclaw_sandbox as oc; print(oc.chat(\"hi\"))'");
  console.log(r.stdout);
});
// on exit: the sandbox is stopped and its 1Claw agent deleted (its token is revoked)
```

```bash
npm install
npx tsx examples/01-hello.ts     # no key inside, a Shroud model call, then revocation (200 -> 401)
npx tsx examples/02-triage.ts    # 1Claw withholds a message that hides a prompt injection
npx tsx examples/03-fleet.ts     # a fleet, one identity each; fire one -> 401, the rest -> 200
```

Reads the same `.env` as the Python starter (`BOAT_API_KEY`, `ONECLAW_API_KEY`, `ONECLAW_PARENT_AGENT_ID`,
`ONECLAW_VAULT_ID`). See the [repository README](../README.md) for the full story, setup and the honest note on
boat's open egress.
