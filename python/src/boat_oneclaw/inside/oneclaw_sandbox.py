"""1Claw + boat's AI proxy, from inside a boat sandbox. Standard library only.

Two layers, two jobs, and no model key in the sandbox either way:

  * The model key is held by **boat's AI credentials proxy**. The sandbox gets only a placeholder bearer token and a
    proxy base URL (a `boatpx_` placeholder and BOAT_AI_PROXY_URL); boat swaps in the real key at its edge. `chat()` calls
    that proxy — 1Claw is not in the model path.
  * **1Claw** is the sandbox's short-lived, scoped, revocable identity (ONECLAW_TOKEN), and it screens untrusted input
    (`inspect` / `read_untrusted`) before the model ever sees it. Delete this sandbox's 1Claw agent and the token stops
    working mid-flight — model calls through boat's proxy and screening through 1Claw both die with the identity.

    import oneclaw_sandbox as oc

    oc.chat("Summarise this repo")                    # a model call through boat's proxy (no key in the sandbox)
    verdict = oc.inspect(open("README.md").read())    # 1Claw: is this text trying to instruct an agent?
    text = oc.read_untrusted("README.md")             # the file, or a refusal if 1Claw withholds it
    oc.call("payments", "/v1/charges")                # an API call 1Claw makes for you: the secret never comes here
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

# boat's AI proxy (the model path). With `boat ai proxy on`, boat injects BOAT_AI_PROXY_URL and, for each model
# credential connected to the account, a placeholder ("boatpx_...") in that provider's usual variable. The proxy
# mirrors each provider's API under /<provider>/ and swaps the placeholder for the real key on boat's side.
PROXY = os.environ.get("BOAT_AI_PROXY_URL", "").rstrip("/")
ROUTES = {  # provider: (variables that may hold its placeholder, path under the proxy, default model, wire format)
    "openrouter": (("OPENROUTER_API_KEY",), "/openrouter/api/v1/chat/completions", "anthropic/claude-haiku-4.5", "openai"),
    "anthropic": (("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"), "/anthropic/v1/messages", "claude-haiku-4-5", "anthropic"),
    "openai": (("OPENAI_API_KEY",), "/openai/v1/chat/completions", "gpt-4o-mini", "openai"),
}


def is_placeholder(value):
    """boat's proxy placeholders are not keys: they only work through boat's proxy, while this sandbox is alive."""
    return "boatpx_" in str(value)  # some carry a provider-style prefix in front, e.g. sk-ant-oat01-boatpx_...


def model_route(provider=None):
    """(provider, placeholder, url, default model, wire format) for the model credential boat injected."""
    wanted = provider or os.environ.get("ONECLAW_PROVIDER")
    for name in ([wanted] if wanted else ROUTES):
        if name not in ROUTES:
            raise OneClawError(0, f"unknown provider {name!r}: use one of {', '.join(ROUTES)}")
        names, path, model, wire = ROUTES[name]
        key = next((os.environ[n] for n in names if os.environ.get(n)), "")
        if PROXY and key:
            return name, key, PROXY + path, model, wire
    raise OneClawError(0, "boat's AI proxy has no model credential for this sandbox. Turn it on (`boat ai proxy on`), "
                          "connect a model key (`boat ai`), then start the sandbox again.")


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


def chat(prompt=None, *, messages=None, system=None, model=None, max_tokens=2000, timeout=300, provider=None,
         reasoning_effort=None):
    """One model call through boat's AI proxy. Returns the reply text.

    No model key is in the sandbox: the request carries boat's placeholder, which boat swaps for the real key on its
    side. 1Claw is not in this path — screen untrusted input with `inspect`/`read_untrusted` first. The provider is
    whichever credential boat injected (or `provider=` / ONECLAW_PROVIDER); `model` defaults to ONECLAW_MODEL, then to
    a small model of that provider. `reasoning_effort` is accepted for compatibility and ignored."""
    _name, key, url, default_model, wire = model_route(provider)
    msgs = list(messages or [])
    if prompt is not None:
        msgs.append({"role": "user", "content": prompt})
    body = {"model": model or os.environ.get("ONECLAW_MODEL") or default_model, "max_tokens": max_tokens}
    headers = {"content-type": "application/json", "authorization": f"Bearer {key}"}
    if wire == "anthropic":
        headers["anthropic-version"] = "2023-06-01"
        if system:
            body["system"] = system  # a top-level field in the Messages API, not a message
    elif system:
        msgs.insert(0, {"role": "system", "content": system})
    body["messages"] = msgs
    req = urllib.request.Request(url, method="POST", data=json.dumps(body).encode(), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise OneClawError(e.code, e.read()[:300].decode(errors="replace")) from None
    if wire == "anthropic":
        text = "".join(b.get("text", "") for b in out.get("content", []) if b.get("type") == "text")
    else:
        text = (out.get("choices") or [{}])[0].get("message", {}).get("content") or ""
    if not text.strip():
        raise OneClawError(200, f"the model returned no text; raise max_tokens (it was {max_tokens})")
    return text


def call(binding, path="/", *, method="GET", query=None, body=None, headers=None, timeout=60):
    """An HTTP call 1Claw makes for this sandbox through a binding the host set up. The sandbox sends no credential
    and never sees one: 1Claw adds it on its side and redacts it from what comes back. Returns
    {"status": int, "headers": {...}, "body": ...}; raises if 1Claw refuses or the call itself fails."""
    if query:
        import urllib.parse
        path += ("&" if "?" in path else "?") + urllib.parse.urlencode(query)
    params = {"method": method.upper(), "path": path}
    if body is not None:
        params["body"] = body
    if headers:
        params["headers"] = headers
    out = request("POST", f"{API}/v1/agents/{AGENT_ID}/execute",
                  {"binding": binding, "intent_type": "http", "params": params}, timeout=timeout)
    if out.get("status") != "success":
        raise OneClawError(502, f"the {binding} call failed: {str(out.get('error'))[:200]}")
    return out.get("result") or {}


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
