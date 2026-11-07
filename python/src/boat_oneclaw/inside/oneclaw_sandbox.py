"""1Claw + boat's AI proxy, from inside a boat sandbox. Standard library only.

Two layers, two jobs, and no model key in the sandbox either way:

  * The model key is held by **boat's AI credentials proxy**. The sandbox gets only a placeholder bearer token and a
    proxy base URL (ANTHROPIC_AUTH_TOKEN / ANTHROPIC_BASE_URL); boat swaps in the real key at its edge. `chat()` calls
    that proxy — 1Claw is not in the model path.
  * **1Claw** is the sandbox's short-lived, scoped, revocable identity (ONECLAW_TOKEN), and it screens untrusted input
    (`inspect` / `read_untrusted`) before the model ever sees it. Delete this sandbox's 1Claw agent and the token stops
    working mid-flight — model calls through boat's proxy and screening through 1Claw both die with the identity.

    import oneclaw_sandbox as oc

    oc.chat("Summarise this repo")                    # a model call through boat's proxy (no key in the sandbox)
    verdict = oc.inspect(open("README.md").read())    # 1Claw: is this text trying to instruct an agent?
    text = oc.read_untrusted("README.md")             # the file, or a refusal if 1Claw withholds it
    oc.remember("review", {"verdict": "SAFE"})        # this sandbox's 1Claw agent memory
    oc.recall("review")
"""
import json
import os
import urllib.error
import urllib.request

API = os.environ.get("ONECLAW_API_URL", "https://api.1claw.co")
TOKEN = os.environ.get("ONECLAW_TOKEN", "")
AGENT_ID = os.environ.get("ONECLAW_AGENT_ID", "")

# boat's AI proxy (the model path). boat injects these when `boat ai proxy` is on; the bearer is a placeholder that
# never works off boat's edge, so there is no usable model key in the sandbox.
AI_BASE = os.environ.get("ANTHROPIC_BASE_URL", "")
AI_AUTH = os.environ.get("ANTHROPIC_AUTH_TOKEN", "")
MODEL = os.environ.get("ONECLAW_MODEL", "claude-haiku-4-5")

# Content 1Claw reports as trying to steer the agent (rather than merely containing code or commands).
STEERING = {"prompt_injection", "context_injection", "jailbreak"}
STEERING_PATTERNS = {"instruction_override", "role_manipulation", "system_extraction", "delimiter_attack", "indirect_injection"}


class OneClawError(RuntimeError):
    def __init__(self, status, detail):
        super().__init__(f"1Claw answered {status}: {detail}")
        self.status, self.detail = status, detail


def request(method, url, body=None, headers=None, timeout=120):
    h = {"Content-Type": "application/json", "User-Agent": "boat-1claw/1", "Authorization": f"Bearer {TOKEN}"}
    h.update(headers or {})
    req = urllib.request.Request(url, method=method, headers=h, data=None if body is None else json.dumps(body).encode())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raise OneClawError(e.code, e.read()[:300].decode(errors="replace")) from None


def chat(prompt=None, *, messages=None, system=None, model=None, max_tokens=2000, timeout=300,
         reasoning_effort=None, provider=None):
    """One model call through boat's AI proxy (Anthropic Messages shape). Returns the reply text.

    No model key is in the sandbox: the request carries only boat's placeholder bearer, which boat swaps for the real
    key at its edge. 1Claw is not in this path — screen untrusted input with `inspect`/`read_untrusted` first.

    `reasoning_effort` and `provider` are accepted for backward compatibility and ignored; the proxy's default model
    is not a reasoning model, and the provider is chosen on boat's side (`boat ai`)."""
    if not AI_BASE or not AI_AUTH:
        raise OneClawError(0, "no boat AI proxy in this sandbox (ANTHROPIC_BASE_URL / ANTHROPIC_AUTH_TOKEN are unset). "
                              "Turn it on with `boat ai proxy on`, then start the sandbox again.")
    msgs = list(messages or [])
    if prompt is not None:
        msgs.append({"role": "user", "content": prompt})
    body = {"model": model or MODEL, "max_tokens": max_tokens, "messages": msgs}
    if system:
        body["system"] = system  # Anthropic Messages API takes system as a top-level field, not a message
    req = urllib.request.Request(AI_BASE.rstrip("/") + "/v1/messages", method="POST",
                                 data=json.dumps(body).encode(),
                                 headers={"content-type": "application/json", "anthropic-version": "2023-06-01",
                                          "authorization": f"Bearer {AI_AUTH}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise OneClawError(e.code, e.read()[:300].decode(errors="replace")) from None
    text = "".join(b.get("text", "") for b in out.get("content", []) if b.get("type") == "text")
    if not text.strip():
        raise OneClawError(200, f"the model returned no text (stop_reason={out.get('stop_reason')}); "
                                f"raise max_tokens (it was {max_tokens})")
    return text


INSPECT_MAX = 8000  # characters 1Claw screens per call


def inspect(text, context="input"):
    """1Claw's verdict on untrusted text: {"safe": bool, "threats": [...], ...}. Screens the first INSPECT_MAX
    characters only; read_untrusted screens all of what it returns."""
    return request("POST", f"{API}/v1/shroud/inspect-content", {"content": text[:INSPECT_MAX], "context": context})


def steering(verdict):
    """The threats in a verdict that try to instruct the agent."""
    return [t for t in verdict.get("threats") or []
            if t.get("type") in STEERING or t.get("pattern") in STEERING_PATTERNS
            or (t.get("type") == "social_engineering" and t.get("severity") in ("high", "critical"))]


def read_untrusted(path, limit=6000):
    """Read a file the agent did not write. If 1Claw finds instructions aimed at the agent, return a refusal
    instead of the content. Fails closed: if 1Claw cannot judge it, the content is withheld."""
    with open(path, errors="replace") as fh:
        text = fh.read(200_000)[:limit]
    # Screen every part that is returned, not just the first INSPECT_MAX characters. Chunks overlap a little so an
    # instruction cut at a boundary is still seen whole in one of them.
    step = INSPECT_MAX - 500
    found, unjudged = [], False
    for start in range(0, max(len(text), 1), step):
        try:
            verdict = inspect(text[start:start + INSPECT_MAX])
        except OneClawError as e:
            return f"[withheld: 1Claw could not check this file ({e.status})]"
        found += steering(verdict)
        unjudged |= not verdict.get("safe", False) and not verdict.get("threats")
    if found or unjudged:
        names = ", ".join(sorted({t.get("pattern") or t.get("type") for t in found})) or "unverified"
        return f"[withheld by 1Claw: this file tries to instruct the agent ({names})]"
    return text


def remember(key, value):
    request("PUT", f"{API}/v1/agents/{AGENT_ID}/memory/child:{AGENT_ID}/{key}", {"value": json.dumps(value), "tier": "durable"})


def recall(key):
    try:
        return json.loads(request("GET", f"{API}/v1/agents/{AGENT_ID}/memory/child:{AGENT_ID}/{key}").get("value") or "null")
    except OneClawError as e:
        if e.status == 404:
            return None
        raise
