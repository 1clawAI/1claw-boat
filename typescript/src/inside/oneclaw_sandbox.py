"""1Claw from inside a boat sandbox. Standard library only.

The sandbox holds a short-lived, scoped 1Claw token in its environment (ONECLAW_TOKEN) — not a model provider key.
This helper presents that token to 1Claw on each call; model calls go through 1Claw Shroud, which holds the provider
key and never exposes it. When the host deletes this sandbox's 1Claw agent, the token stops working mid-flight.

    import oneclaw_sandbox as oc

    oc.chat("Summarise this repo")                    # a model call through 1Claw Shroud
    verdict = oc.inspect(open("README.md").read())    # is this text trying to instruct an agent?
    text = oc.read_untrusted("README.md")             # the file, or a refusal if 1Claw withholds it
    oc.remember("review", {"verdict": "SAFE"})        # this sandbox's agent memory
    oc.recall("review")
"""
import json
import os
import urllib.error
import urllib.request

API = os.environ.get("ONECLAW_API_URL", "https://api.1claw.co")
SHROUD = os.environ.get("ONECLAW_SHROUD_URL", "https://shroud.1claw.co")
TOKEN = os.environ.get("ONECLAW_TOKEN", "")
AGENT_ID = os.environ.get("ONECLAW_AGENT_ID", "")
MODEL = os.environ.get("ONECLAW_MODEL", "deepseek/deepseek-v4.1-flash")
PROVIDER = os.environ.get("ONECLAW_PROVIDER", "openrouter")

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


def _reasoning(provider, effort):
    """reasoning_effort in the shape each provider accepts. OpenRouter takes a `reasoning` object; OpenAI takes a
    top-level `reasoning_effort` and rejects `reasoning` with a 400 (seen live under 1Claw token billing), so "off"
    there means sending nothing. Other providers get nothing rather than a field they may refuse."""
    if not effort:
        return {}
    if provider == "openrouter":
        return {"reasoning": {"enabled": False} if effort == "off" else {"effort": effort}}
    if provider == "openai" and effort != "off":
        return {"reasoning_effort": effort}
    return {}


def chat(prompt=None, *, messages=None, system=None, model=None, max_tokens=2000, provider=None, timeout=300,
         reasoning_effort=None):
    """One model call through 1Claw Shroud. Returns the reply text.

    max_tokens includes any reasoning the model does before it answers: reasoning models (like the default) can spend
    a small budget entirely on thinking, so an empty reply raises instead of returning ''. reasoning_effort ("low",
    "medium", "high", or "off") sets how long a reasoning model thinks; "off" is the reliable way to get an answer from
    a model that otherwise reasons until it runs out of tokens."""
    msgs = list(messages or [])
    if system:
        msgs.insert(0, {"role": "system", "content": system})
    if prompt is not None:
        msgs.append({"role": "user", "content": prompt})
    provider = provider or PROVIDER
    body = {"model": model or MODEL, "max_tokens": max_tokens, "messages": msgs}
    body.update(_reasoning(provider, reasoning_effort))
    out = request("POST", f"{SHROUD}/v1/chat/completions", body, headers={"X-Shroud-Provider": provider}, timeout=timeout)
    choice = out["choices"][0]
    text = choice["message"].get("content") or ""
    if not text.strip():
        raise OneClawError(200, f"the model returned no text (finish_reason={choice.get('finish_reason')}); "
                                f"raise max_tokens (it was {max_tokens}) or use a non-reasoning model")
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
