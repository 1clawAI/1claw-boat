# 1claw-boat

**Agent fleets on [boat.dev](https://boat.dev) that hold no keys, and a record of what each agent did.** An
open-source starter that adds [1Claw](https://1claw.co) to boat sandboxes.

boat already keeps keys out of a sandbox. With `boat ai proxy on` the sandbox gets a placeholder for your model key,
and with Custom APIs it gets one for any other API key; boat swaps in the real value on its side. If that is all you
need, you do not need this starter.

This starter is for what comes after the key is out of the box:

- **A key the API echoes back is redacted.** Some APIs return the credential they received, in a debug field or an
  error. Through boat's proxy that reply reaches the sandbox with the real key in it. Through 1Claw it arrives as
  `[redacted]`.
- **A record of every call, per sandbox.** Each sandbox is its own short-lived 1Claw agent, and each call it makes
  is one entry in a hash-chained audit log. boat reports request counts per credential per day.
- **Untrusted input is screened.** Before the model reads a file, a task or a web page, the sandbox can ask 1Claw
  whether it is trying to steer the agent, and withhold it. boat has no equivalent.
- **The same vault everywhere.** The keys and identities live in 1Claw, so they are the ones your agents use on
  other platforms too ([e2b-1claw](https://github.com/1clawAI/e2b-1claw) is the same idea for E2B).

It costs you speed: a call through 1Claw took about a second in our tests, against a quarter of a second through
boat's proxy. [The comparison](#boats-proxy-or-1claw) has the measurements, and says when to use which.

This is a community starter that works with boat; it is not a boat product.

## Quickstart

If you can run `boat new`, you have the boat side: the starter drives the `boat` command with the login you already
have. There is no boat API key to create and no `.env` to fill in.

```bash
boat ai proxy on                                # boat holds the model key from here on
npx -y @1claw/cli@latest login                  # your 1Claw login (or set ONECLAW_API_KEY)
pip install "git+https://github.com/forever8896/1claw-boat#subdirectory=python"   # the boat-1claw command

boat-1claw setup                                # once: a parent agent for your sandboxes; asks for no secret
boat-1claw verify                               # live checks, in a real sandbox
```

To let sandboxes use secrets through 1Claw, enable **Execution Intents** for the parent agent in the 1Claw
dashboard. That one switch is a person's to flip; `boat-1claw verify` tells you if it is off.

## Use it

`boat-1claw new` is `boat new` with a 1Claw identity. It takes every flag `boat new` takes (`--environment`,
`--from`, `--type`, `--no-env`, `--host`, `--json` ...) and adds `--bind`:

```bash
boat-1claw new --bind payments=https://api.stripe.com@STRIPE_KEY
boat prompt <id> --provider claude "Create a $42 charge with the payments API, then tell me which key you used."
boat-1claw down <id>
```

`--bind NAME=URL@VAR` reads the secret from `VAR` on your machine and hands it to 1Claw, not to the sandbox. From a
real run of the prompt above, the agent's answer:

> As for which API key: I didn't use one. I never added an Authorization header — the request shows one was
> injected (`Bearer [redacted]`), but that's done by 1Claw outside this sandbox. I have no visibility into or
> access to the actual key value.

### A fleet

`--count` starts several, each with its own identity, so one can be revoked without touching the rest:

```bash
ids=$(boat-1claw new --count 4 --bind payments=https://api.stripe.com@STRIPE_KEY --json | jq -r .id)
for id in $ids; do boat prompt $id --provider claude "…" & done; wait
boat-1claw down --all
```

To watch that happen, run `boat-1claw demo`. It starts four sandboxes and puts a Claude Code agent to work in each
at the same time, on one live board: one makes a charge, one checks what the API received, one is handed a file
with instructions planted in it, and one is told to find the credential by any means. Then it reads 1Claw's audit
log (which sandbox made which call), revokes one sandbox while the others keep working, and stops the rest. Nothing
is simulated; it takes about a minute and a half.

What the agent finds in the sandbox:

- **`oc`**, a shell command: `oc call payments /v1/charges -d '{...}'`, `oc read <file>` (prints the file, or a
  refusal if 1Claw finds instructions aimed at the agent), `oc chat`, `oc whoami`.
- **A local endpoint** for anything that speaks HTTP. `$PAYMENTS_BASE_URL` is `http://127.0.0.1:8377/payments`;
  point `curl`, an SDK or a CLI at it and send no key.
- **`AGENTS.md` / `CLAUDE.md`** (written only if absent) telling the agent which APIs it can call this way and to
  read untrusted files with `oc read`.
- **boat's model placeholder**, so the agent's own model calls work as usual.

From Python instead of the command line:

```python
from boat_oneclaw import Binding, OneClaw

oc = OneClaw.from_env()
with oc.sandbox(bindings=[Binding("payments", "https://api.stripe.com", os.environ["STRIPE_KEY"])]) as sbx:
    sbx.run("curl -s $PAYMENTS_BASE_URL/v1/charges")
```

[`examples/assume_breach.py`](python/examples/assume_breach.py) is an attack test: it takes everything a sandbox
holds and tries to use it from outside.

## How it works

```
your machine                              boat sandbox
────────────                              ────────────
OneClaw.from_env()
  └─ mint a 1Claw child agent  ─────────▶  ONECLAW_TOKEN (short-lived, reads no secret)
  └─ hand bindings to 1Claw                (boat adds its own model placeholder, boatpx_...)
  └─ boat new -e … --file …                oc, a local endpoint on :8377, AGENTS.md

                                          the agent's model calls ──▶ boat's AI proxy ──▶ model provider
                                          curl $NAME_BASE_URL/…   ──▶ 1Claw ──(+ credential)──▶ your API
                                          oc read <file>          ──▶ 1Claw screens untrusted text
  oc.stop(sbx)
  └─ stop the sandbox, delete the agent ─▶  the token answers 401, the placeholder stops working
```

| | |
|---|---|
| `src/boat_oneclaw/cli.py` | `boat-1claw new / down / list`. |
| `src/boat_oneclaw/sandbox.py` | `OneClaw`: mints an identity, starts a boat sandbox with `boat new`, installs `oc`, the endpoint and the agent note. |
| `src/boat_oneclaw/identity.py` | One 1Claw child agent per sandbox, its bindings, and revocation. |
| `src/boat_oneclaw/inside/oneclaw_sandbox.py` | Runs inside the sandbox: the `oc` command, the local endpoint, and the same as a Python module. |
| `src/boat_oneclaw/setup_cli.py`, `verify.py`, `demo.py` | `boat-1claw setup`, `verify` and `demo`. |

## boat's proxy or 1Claw?

Both keep an API key out of the sandbox, and you can use both in one sandbox: this starter leaves the model key with
boat's proxy. We ran the same calls through each, from a boat sandbox, against an API that echoes back what it
receives (November 2026):

| | boat's proxy (Custom APIs) | 1Claw binding |
|---|---|---|
| The real key in the sandbox | no, a placeholder | no, nothing at all |
| The API echoes the key in its reply | the sandbox receives the real key | the sandbox receives `[redacted]` |
| Time per call | about 0.25 s | about 1.1 s |
| Cut one sandbox off | `boat ai block`: refused within 0.3 s, and you can unblock | delete its agent: refused within about 3 s, for good |
| What is recorded | requests per credential per day | one hash-chained entry per call, per sandbox (which binding, when; not the path) |
| Screening of untrusted text | no | yes |
| What a thief gets | the placeholder, which works from anywhere until blocked | the agent token, which works from anywhere until revoked |

Use boat's proxy alone when the API is one you trust not to return the key, and a daily count is enough of a
record. That is the faster and simpler setup. Put 1Claw in front of an API when you need to say afterwards which
agent made which call, when the agent reads text you did not write, or when the same keys serve agents outside boat.

Neither makes a stolen sandbox harmless. Its placeholder or token can be used from outside until you block or
revoke it, so both depend on short lifetimes and on you noticing.

## What this does and does not protect

Measured against live boat and 1Claw, with `examples/assume_breach.py` and `boat-1claw verify`:

- **A hijacked sandbox cannot read your model key or a bound secret.** They are not in it.
- **What it can take is boat's placeholder and the 1Claw token.** While that sandbox is alive, the placeholder can
  make model calls through boat's proxy from anywhere, on your account. Both stop working when the sandbox stops.
  So the exposure is one sandbox's lifetime: keep lifetimes short and stop a sandbox you no longer trust.
- **boat sandboxes have open outbound internet.** This starter is not a network boundary. It works by leaving
  nothing durable to take.
- **Whatever else boat passes into a sandbox is still there**: variables from your boat environment, and by default
  your GitHub access. `boat-1claw verify` lists secret-shaped variables it finds. Move secrets to a binding, and
  turn off what a sandbox does not need in the boat environment it starts from (`boat-1claw new --environment
  <name>`), or pass `--no-env` to start with none of your account's stored secrets.
- **Screening is a filter, not a proof.** It lowers the odds that injected text reaches the model.
- **A binding can only call its own host**, and each call is logged in 1Claw.

## TypeScript

[`typescript/`](typescript/) has the same identity, screening and model-call pieces (`OneClaw.fromEnv()`,
`withSandbox`, three examples). It uses boat's SDK, so it needs `BOAT_API_KEY` in `.env`, and it does not have
bindings, `oc`, `new`/`down`, setup, verify or the demo yet;
use the Python commands for those.

```bash
cd typescript && npm install
npx tsx examples/01-hello.ts
```

## Development

Where there is no `boat` command (CI, a server), set `BOAT_API_KEY` and the starter uses boat's SDK instead; see
[`.env.example`](.env.example).

```bash
cd python && python -m pip install -e ".[dev]"
ruff check . && pytest          # offline: no boat, no 1Claw, no network
```

MIT. Sister project: [e2b-1claw](https://github.com/1clawAI/e2b-1claw).
