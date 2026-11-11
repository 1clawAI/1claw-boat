# 1claw-boat

**Agent fleets on [boat.dev](https://boat.dev), with no keys in the sandboxes.** An open-source starter that adds
[1Claw](https://1claw.co) to boat sandboxes.

boat already keeps your **model key** out of a sandbox: with `boat ai proxy on`, the sandbox gets a placeholder and
boat swaps in the real key on its side. This starter adds what a model-key proxy does not cover:

- **Every other secret stays out too.** A payments key, a database password, a token for some API: hand it to 1Claw
  as a `Binding`. The sandbox calls `oc.call("payments", ...)`; 1Claw makes the request, adds the credential on its
  side and redacts it from the reply. The secret is never in the sandbox, going out or coming back.
- **One identity per sandbox.** Each sandbox is its own short-lived 1Claw agent, a child of a parent with strict
  guardrails. It can read no vault secret unless you grant a path.
- **Untrusted input is screened.** Before the model reads a file, a task or a web page, the sandbox can ask 1Claw
  whether it is trying to steer the agent, and withhold it.
- **Revocation is per sandbox.** Stop one and its 1Claw token answers `401` and boat's placeholder stops working.
  The rest of the fleet keeps running.

This is a community starter that works with boat; it is not a boat product.

## Quickstart

```bash
boat ai proxy on                                # boat holds the model key from here on
cp .env.example .env
boat api-key create boat-1claw --preset ci      # prints the key once; put it in .env as BOAT_API_KEY
                                                # and a 1Claw user key (1ck_...) as ONECLAW_API_KEY
cd python && python -m pip install -e .

boat-1claw-setup                                # a parent agent for your sandboxes; asks for no secret
boat-1claw-verify                               # live checks, in a real sandbox
python examples/01_hello.py
```

To use `Binding`, enable **Execution Intents** for the parent agent in the 1Claw dashboard. That one switch is a
person's to flip; everything else works without it, and `boat-1claw-verify` tells you if it is off.

## Your app

On your machine:

```python
from boat_oneclaw import Binding, OneClaw

oc = OneClaw.from_env()
with oc.sandbox(bindings=[Binding("payments", "https://api.stripe.com", os.environ["STRIPE_KEY"])]) as sbx:
    sbx.run("python agent.py")
```

Inside the sandbox (`agent.py`, standard library only):

```python
import oneclaw_sandbox as oc

oc.chat("Summarise this repo")              # a model call through boat's proxy
text = oc.read_untrusted("README.md")       # the file, or a refusal if 1Claw withholds it
oc.call("payments", "/v1/charges")          # 1Claw makes the call; the key never comes here
```

## Examples

| | |
|---|---|
| [`01_hello.py`](python/examples/01_hello.py) | One sandbox with no real model key, a model call through boat's proxy, then revocation: the same token flips `200` → `401`. |
| [`02_triage.py`](python/examples/02_triage.py) | A triage agent handed two untrusted messages; 1Claw withholds the one hiding a prompt injection. |
| [`03_fleet.py`](python/examples/03_fleet.py) | A fleet, one identity each; fire one and only its token dies. |
| [`04_poisoned_fleet.py`](python/examples/04_poisoned_fleet.py) | Review agents reading untrusted repos, one booby-trapped. `--windows` opens a terminal per sandbox. |
| [`05_assume_breach.py`](python/examples/05_assume_breach.py) | Hijack a sandbox and take everything it holds, then try to use it from outside. |
| [`06_bindings.py`](python/examples/06_bindings.py) | A secret the sandbox uses but never holds: 1Claw makes the API call and redacts the credential from the reply. |

## How it works

```
your machine                              boat sandbox
────────────                              ────────────
OneClaw.from_env()
  └─ mint a 1Claw child agent  ─────────▶  ONECLAW_TOKEN (short-lived, reads no secret)
  └─ hand bindings to 1Claw                (boat adds its own model placeholder, boatpx_...)
  └─ boat.create(env=…)

                                          oc.chat(…)   ──▶ boat's AI proxy ──▶ model provider
                                          oc.call(…)   ──▶ 1Claw ──(+ credential)──▶ your API
                                          oc.inspect(…)──▶ 1Claw screens untrusted text
  oc.stop(sbx)
  └─ stop the sandbox, delete the agent ─▶  the token answers 401, the placeholder stops working
```

| | |
|---|---|
| `src/boat_oneclaw/sandbox.py` | `OneClaw`: mints an identity, starts a boat sandbox, uploads the helper. |
| `src/boat_oneclaw/identity.py` | One 1Claw child agent per sandbox, its bindings, and revocation. |
| `src/boat_oneclaw/inside/oneclaw_sandbox.py` | Runs inside the sandbox: `chat`, `call`, `inspect` / `read_untrusted`, `remember` / `recall`. |
| `src/boat_oneclaw/setup_cli.py`, `verify.py` | `boat-1claw-setup` and `boat-1claw-verify`. |

## What this does and does not protect

Measured against live boat and 1Claw, with `examples/05_assume_breach.py` and `boat-1claw-verify`:

- **A hijacked sandbox cannot read your model key or a bound secret.** They are not in it.
- **What it can take is boat's placeholder and the 1Claw token.** While that sandbox is alive, the placeholder can
  make model calls through boat's proxy from anywhere, on your account. Both stop working when the sandbox stops.
  So the exposure is one sandbox's lifetime: keep lifetimes short and stop a sandbox you no longer trust.
- **boat sandboxes have open outbound internet.** This starter is not a network boundary. It works by leaving
  nothing durable to take.
- **Other variables in your boat environment are still in every sandbox.** `boat-1claw-verify` lists any it finds.
  Move those secrets to a `Binding`.
- **Screening is a filter, not a proof.** It lowers the odds that injected text reaches the model.
- **A binding can only call its own host**, and each call is logged in 1Claw.

## TypeScript

[`typescript/`](typescript/) has the same identity, screening and model-call pieces (`OneClaw.fromEnv()`,
`withSandbox`, three examples, the same `.env`). It does not have `Binding`, setup or verify yet; use the Python
commands for those.

```bash
cd typescript && npm install
npx tsx examples/01-hello.ts
```

## Development

```bash
cd python && python -m pip install -e ".[dev]"
ruff check . && pytest          # offline: no boat, no 1Claw, no network
```

MIT. Sister project: [e2b-1claw](https://github.com/1clawAI/e2b-1claw).
