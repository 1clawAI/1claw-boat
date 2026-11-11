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

From a shell (the starter installs this file as `oc`):

    oc call payments /v1/charges -X POST -d '{"amount": 4200}'
    oc read README.md            # the file if 1Claw clears it, a refusal if not
    oc chat "Summarise this"
    oc whoami

And for tools that just need a base URL (curl, SDKs, CLIs): a local endpoint, started with the sandbox, forwards
http://127.0.0.1:8377/<binding>/... through 1Claw. Each binding's URL is in <BINDING>_BASE_URL.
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


# ---- the local endpoint and the `oc` command -------------------------------------------------------------------------
PORT = int(os.environ.get("ONECLAW_PROXY_PORT", "8377"))
FORWARD = {"accept", "content-type", "idempotency-key"}  # request headers passed on; never an Authorization header


def proxied(binding, path, method, raw, headers):
    """One request through a binding, for the local endpoint. Returns (status, content type, bytes)."""
    body = None
    if raw:
        try:
            body = json.loads(raw)
        except ValueError:
            body = raw.decode(errors="replace")
    try:
        r = call(binding, path, method=method, body=body,
                 headers={k: v for k, v in headers.items() if k.lower() in FORWARD} or None)
        status, payload = int(r.get("status") or 502), r.get("body")
    except OneClawError as e:
        status, payload = (e.status if 400 <= e.status < 600 else 502), {"error": f"1Claw: {e.detail}"}
    if isinstance(payload, str):
        return status, "text/plain; charset=utf-8", payload.encode()
    return status, "application/json", json.dumps(payload).encode()


def serve(port=PORT):
    """http://127.0.0.1:<port>/<binding>/<path> -> the same path on that binding's API, made by 1Claw."""
    import http.server

    class Handler(http.server.BaseHTTPRequestHandler):
        def handle_any(self):
            binding, _, rest = self.path.lstrip("/").partition("/")
            n = int(self.headers.get("content-length") or 0)
            status, ctype, data = proxied(binding, "/" + rest, self.command, self.rfile.read(n) if n else b"", dict(self.headers))
            self.send_response(status)
            self.send_header("content-type", ctype)
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = handle_any

        def log_message(self, *args):
            pass

    http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


def main(argv=None):
    import argparse
    import sys
    ap = argparse.ArgumentParser(prog="oc", description="1Claw from this sandbox's shell.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("call", help="an API call through a binding; 1Claw adds the credential")
    c.add_argument("binding")
    c.add_argument("path", nargs="?", default="/")
    c.add_argument("-X", "--method", default=None)
    c.add_argument("-d", "--data", help="request body (JSON, or @file)")
    r = sub.add_parser("read", help="print a file you did not write, unless 1Claw finds instructions aimed at you")
    r.add_argument("file")
    ch = sub.add_parser("chat", help="one model call through boat's proxy")
    ch.add_argument("prompt")
    sub.add_parser("whoami", help="this sandbox's identity and what it may use")
    sub.add_parser("proxy", help="run the local endpoint (the starter starts it for you)")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "call":
            data = a.data
            if data and data.startswith("@"):
                with open(data[1:]) as fh:
                    data = fh.read()
            body = None
            if data:
                try:
                    body = json.loads(data)
                except ValueError:
                    body = data
            out = call(a.binding, a.path, method=a.method or ("POST" if data else "GET"), body=body)
            payload = out.get("body")
            print(payload if isinstance(payload, str) else json.dumps(payload, indent=2))
            return 0 if int(out.get("status") or 0) < 400 else 1
        if a.cmd == "read":
            text = read_untrusted(a.file, limit=200_000)
            print(text)
            return 1 if text.startswith("[withheld") else 0
        if a.cmd == "chat":
            print(chat(a.prompt))
        elif a.cmd == "whoami":
            names = [n for n in os.environ.get("ONECLAW_BINDINGS", "").split(",") if n]
            print(f"1Claw agent {AGENT_ID}")
            print("model calls: " + (f"boat's proxy ({model_route()[0]})" if PROXY else "no boat proxy in this sandbox"))
            for n in names:
                print(f"binding {n}: oc call {n} <path>   or   {os.environ.get(n.upper().replace('-', '_') + '_BASE_URL', '')}")
            if not names:
                print("no bindings")
        elif a.cmd == "proxy":
            serve()
    except OneClawError as e:
        print(f"oc: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
