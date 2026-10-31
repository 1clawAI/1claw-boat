# boat-1claw

**Give every [boat.dev](https://boat.dev) sandbox its own [1Claw](https://1claw.co) identity, and no model keys.**

boat gives you cheap, persistent Linux VMs for AI agents. This starter puts 1Claw in front of them so that each
sandbox runs as its *own* short-lived, scoped, revocable agent identity instead of sharing one static key:

- **No model-provider key in the sandbox.** Model calls go through **1Claw Shroud**, which holds the provider key and
  never exposes it. The sandbox carries only a short-lived 1Claw token.
- **One identity per sandbox.** Each sandbox is a *child* of a parent agent with strict guardrails, minted on the host.
  A child can never do more than its parent, and the child's API key never leaves your machine.
- **Screening, not trust.** The in-sandbox helper can ask 1Claw whether a piece of text is trying to steer the agent
  (a prompt injection hidden in a file, a task, a web page) and withhold it before the model ever reads it.
- **Revocation is per identity.** Delete one sandbox's agent and only its token dies — it answers `200` before,
  `401` after. The others keep working.

> **An honest note on egress.** boat sandboxes have open outbound internet and no per-sandbox firewall, so — unlike a
> provider that can inject credentials at the network edge — the 1Claw token rides *inside* the sandbox as an
> environment variable. It is short-lived, scoped and revocable, and Shroud still holds the real provider key, so
> there is no long-lived model key to steal. 1Claw here is the **identity, screening and audit** layer, not a network
> boundary. If you need network containment too, pair it with boat's own environment controls.

## Quickstart

```bash
cp .env.example .env
cd python && python -m pip install -e .

# 1. A boat API key (works on the free trial)
boat api-key create boat-1claw --preset ci      # prints the key once; put it in .env as BOAT_API_KEY

# 2. 1Claw: a parent agent + a vault holding your model key. Either reuse ones from another 1Claw starter
#    (paste their IDs into .env), or create them:
boat-1claw-setup                                # writes ONECLAW_PARENT_AGENT_ID / ONECLAW_VAULT_ID to .env

# 3. Prove it, then build on it
boat-1claw-verify                               # live checks: no key inside, scoped token, screening, revocation
python examples/01_hello.py
```

## Examples

| | |
|---|---|
| [`examples/01_hello.py`](python/examples/01_hello.py) | One sandbox with **no** provider key (only a scoped `ONECLAW_TOKEN`), a model call through Shroud from inside it, then revocation — the same token flips `200` → `401`. |
| [`examples/02_triage.py`](python/examples/02_triage.py) | A triage agent handed two untrusted messages; 1Claw **withholds** the one hiding a prompt injection, so the model only answers the benign one. |
| [`examples/03_fleet.py`](python/examples/03_fleet.py) | A fleet of sandboxes, one 1Claw identity each; fire one and only its token dies (`401`) while the rest answer `200`. |
| [`examples/04_poisoned_fleet.py`](python/examples/04_poisoned_fleet.py) | All three at once: a fleet of review agents reading untrusted repos, one booby-trapped. No key to steal, 1Claw **withholds** the poisoned README before the model reads it, then that one identity is revoked (`200` → `401`) while the rest review on. `--windows` opens one terminal per sandbox so you watch it live. |

> **boat free-trial limits:** a trial runs **2 concurrent sandboxes** (and 75 new sandboxes/day), so `03_fleet.py`
> uses two; raise it after the first payment (100+ concurrent). `large`/`xlarge` machine types need a paid plan.

## How it works

```
your machine                              boat sandbox (no model key)
────────────                              ───────────────────────────
OneClaw.from_env()
  └─ mint a 1Claw child agent  ─────────▶  env: ONECLAW_TOKEN (short-lived, scoped)
     (bounded by the parent's guardrails)       ONECLAW_AGENT_ID
  └─ boat.create(env=…)        ─────────▶  the VM boots with that env
  └─ upload the in-sandbox helper ──────▶  /home/user/.oneclaw/oneclaw_sandbox.py

                                          import oneclaw_sandbox as oc
                                          oc.chat(…)     ──▶ 1Claw Shroud ──▶ model provider
                                          oc.inspect(…)  ──▶ 1Claw screens untrusted text
  oc.stop(sbx)
  └─ delete the child agent    ─────────▶  the token now answers 401, mid-flight
```

The pieces:

| | |
|---|---|
| `src/boat_oneclaw/sandbox.py` | `OneClaw` — mints an identity, starts a boat sandbox with the token in its `env`, uploads the helper; `Sandbox.run/stream/write/read`. |
| `src/boat_oneclaw/identity.py` | One 1Claw child agent per sandbox (create, mint token, revoke). |
| `src/boat_oneclaw/inside/oneclaw_sandbox.py` | Runs *inside* the sandbox: `chat` (via Shroud), `inspect`/`read_untrusted` (screening), `remember`/`recall` (agent memory). Carries the token from `ONECLAW_TOKEN`. |
| `examples/01_hello.py` | The hello world above. |

## Setup (1Claw parent + vault)

`boat-1claw-setup` creates both for you. Any 1Claw parent agent with a vault that holds your model provider's key also
works — if you already set one up for another 1Claw starter, reuse those IDs. The `providers/**` secret is what Shroud
reads to call the model; the sandboxes never see it.

### 1Claw LLM token billing (no provider key at all)

With LLM token billing on for your 1Claw organisation (dashboard → Billing), 1Claw calls the model on its own account
and bills you per token, so there is no provider key anywhere — not in the sandbox, not in the vault:

```bash
boat-1claw-setup --token-billing                       # openai / gpt-4o-mini by default
boat-1claw-setup --token-billing --provider google      # gemini-2.5-flash
```

Setup checks that token billing is active before creating anything, leaves the vault empty, and writes
`ONECLAW_BILLING=token` to `.env`; sandboxes then get **no vault policy at all**. OpenRouter is not offered under
token billing.

Spending guardrails go on the parent agent and every sandbox inherits them:

- **One model.** Sandboxes may call only the model chosen at setup (others get `403`); `--any-model` lifts this.
- **A daily budget per sandbox** — $5 by default under `--token-billing`. It is *per sandbox*, so a fleet of N can
  spend up to N × the budget; size it for your fleet. A hijacked sandbox can still spend, now on your 1Claw invoice:
  this is what bounds it.

Change them later with `boat-1claw-setup --set-limits --model <model> --daily-budget 5` (or `--any-model`, or
`--daily-budget 0` to remove it). New sandboxes get the change; running ones keep theirs.

## TypeScript

The same starter in TypeScript (`@boatdev/sdk`) lives in [`typescript/`](typescript/) — `OneClaw.fromEnv()`,
`withSandbox`, and the same three examples, reading the same `.env`:

```bash
cd typescript && npm install
npx tsx examples/01-hello.ts
```

## Status

Complete and verified live on the boat free trial, in **both languages**: `boat-1claw-setup`,
`boat-1claw-verify`, the three examples, offline tests (Python `pytest`, TS `node --test` — no network), and CI
across Python 3.10–3.14 and Node 20/22. Mirrors [e2b-1claw](https://github.com/1clawAI/e2b-1claw).

MIT.
