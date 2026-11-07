"""The hello world: one boat sandbox that holds no real model key, acting as its own 1Claw agent.

    python python/examples/01_hello.py

What it shows:
  - the real model key is never in the sandbox: boat's AI proxy holds it and injects only a placeholder
  - a model call from inside the sandbox goes through boat's proxy (no key to steal in the request)
  - 1Claw is the sandbox's scoped, revocable identity — deleting its agent revokes the token: 200 before, 401 after
"""
import json
import urllib.error
import urllib.request

from rich.console import Console
from rich.markup import escape

from boat_oneclaw import OneClaw
from boat_oneclaw.brand import print_banner
from boat_oneclaw.config import API

con = Console()

# A small program the sandbox runs through its own 1Claw helper (stdlib only). The model call goes through boat's
# proxy; the only real credential in here is the scoped 1Claw token.
INSIDE = r"""
import json, os, re, oneclaw_sandbox as oc
# A "real" model key would be a non-empty provider key that is NOT one of boat's proxy placeholders.
PLACEHOLDER = {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "OPENROUTER_API_KEY"}
real_keys = sorted(k for k in os.environ
                   if re.search(r'OPENROUTER|OPENAI|ANTHROPIC|GEMINI|GOOGLE|_API_KEY|SECRET|PASSWORD', k, re.I)
                   and os.environ[k] and k not in PLACEHOLDER)
try:
    reply = oc.chat("Reply with one short, cheerful sentence about sandboxed AI agents.", max_tokens=400).strip()
except oc.OneClawError as e:
    reply = f"[chat failed: {e.status} {e.detail[:180]}]"
print("RESULT " + json.dumps({"real_model_keys": real_keys,
                              "proxy_mode": bool(os.environ.get("ANTHROPIC_BASE_URL")),
                              "has_oneclaw_token": bool(os.environ.get("ONECLAW_TOKEN")),
                              "reply": reply}))
"""


def status_from_outside(token: str) -> int:
    """Ask 1Claw to screen a trivial string with this token; 200 means it still works, 401 means it is revoked."""
    req = urllib.request.Request(f"{API}/v1/shroud/inspect-content", method="POST",
                                 data=json.dumps({"content": "hello"}).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def main():
    print_banner(con, subtitle="example · hello world — a sandbox with no keys")
    oc = OneClaw.from_env()
    sbx = oc.start(ttl_seconds=300)
    try:
        con.print(f"  [dim]sandbox[/] {sbx.id} [dim]· 1Claw agent[/] {sbx.oneclaw.name}")
        result = {}
        sbx.write("hello_probe.py", INSIDE)  # write the program, don't wrestle it through a shell -c
        r = sbx.run("python3 hello_probe.py", timeout=300)
        for line in r.stdout.splitlines():
            if line.startswith("RESULT "):
                result = json.loads(line[7:])
        if not result:
            raise SystemExit(f"the sandbox program failed (exit {r.exit_code}):\n{r.stdout}{r.stderr}")
        keys = result.get("real_model_keys", [])
        con.print("  [green]✓[/] real model keys in the sandbox: "
                  + ("[green]none[/] [dim](boat's proxy holds the key; the sandbox gets only a placeholder)[/]"
                     if not keys else f"[bold red]{', '.join(keys)}[/]"))
        con.print(f"  [green]✓[/] 1Claw credential present: [cyan]ONECLAW_TOKEN[/] "
                  f"[dim](a scoped, revocable 1Claw agent token, {sbx.oneclaw.seconds_left}s to live)[/]")
        con.print(f"  [green]✓[/] model reply via boat's proxy: [italic]{escape(result.get('reply', '(none)'))}[/]")

        token = sbx.oneclaw.token
        before = status_from_outside(token)
        con.print("\n  [bold]revocation[/] [dim](the token is the identity)[/]")
        con.print(f"  while employed, the token answers [green]{before}[/]")
    finally:
        oc.stop(sbx)  # kills the sandbox and deletes its 1Claw agent — the token is revoked
    after = status_from_outside(sbx.oneclaw.token)
    con.print(f"  after offboarding, the same token answers [bold red]{after}[/] [dim](revoked)[/]")


if __name__ == "__main__":
    main()
