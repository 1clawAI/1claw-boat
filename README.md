# boat-oneclaw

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
# 1. A boat API key (you said you're on the trial — this works on it)
boat api-key create boat-oneclaw --preset ci      # prints the key once; put it in .env as BOAT_API_KEY

# 2. 1Claw: reuse a parent agent + vault from another 1Claw starter, or create them (see "Setup" below),
#    then fill ONECLAW_API_KEY / ONECLAW_PARENT_AGENT_ID / ONECLAW_VAULT_ID in .env
cp .env.example .env            # and fill it in

# 3. Run the hello world
cd python && python -m pip install -e . && python examples/01_hello.py
```

`01_hello.py` starts a sandbox, shows it holds **no** provider key (only a scoped `ONECLAW_TOKEN`), makes a model call
through Shroud from inside it, and then revokes the identity and shows the same token flip from `200` to `401`.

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

Any 1Claw parent agent with a vault that holds your model provider's key works — if you already set one up for another
1Claw starter, reuse those IDs. The `providers/**` secret is what Shroud reads to call the model; the sandboxes never
see it. (A `boat-oneclaw-setup` command that creates these for you is on the roadmap; for now reuse an existing
parent/vault or create them from the 1Claw dashboard.)

Under 1Claw **token billing** there is no provider key at all — 1Claw calls the model on its own account — so set
`ONECLAW_BILLING=token` and the sandboxes get no vault access.

## Status

Python is here and runnable. A TypeScript SDK (`@boatdev/sdk`) port, a `setup` command, and more examples (an agent
that screens an untrusted task, a parallel fleet) mirror the [e2b-oneclaw](https://github.com/forever8896/e2b-oneclaw)
starter and are next.

MIT.
