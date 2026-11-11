"""A secret the sandbox uses but never holds: 1Claw makes the API call for it.

    python python/examples/06_bindings.py

boat's AI proxy keeps the model key out of the sandbox. This is the other half: any other credential your agent needs
(a payments key, a database password, a token for some API). You hand it to 1Claw as a `Binding` when you start the
sandbox; the sandbox calls `oc.call("payments", ...)`, 1Claw adds the credential on its side, makes the call, and
redacts the credential from the reply. Here the "API" is an echo service, so you can see what the upstream received.

Needs Execution Intents enabled for the parent agent (a switch in the 1Claw dashboard).
"""
import json
import secrets

from rich.console import Console
from rich.markup import escape

from boat_oneclaw import Binding, OneClaw
from boat_oneclaw.brand import print_banner

con = Console()
SECRET = "sk_demo_" + secrets.token_hex(12)  # stands in for a real API key; made up for this run

INSIDE = r"""
import json, os, oneclaw_sandbox as oc
r = oc.call("payments", "/post", method="POST", body={"amount": 4200, "currency": "usd"})
seen = r["body"]["headers"].get("authorization", "")
print("RESULT " + json.dumps({"status": r["status"], "upstream_got_credential": seen.startswith("Bearer "),
                              "what_the_sandbox_sees": seen, "echoed_body": r["body"].get("data"),
                              "in_env": any("sk_demo_" in v for v in os.environ.values())}))
"""


def main():
    print_banner(con, subtitle="example · a secret the sandbox uses but never holds")
    oc = OneClaw.from_env()
    with oc.sandbox(ttl_seconds=300, bindings=[Binding("payments", "https://postman-echo.com", SECRET)]) as sbx:
        con.print(f"  [dim]sandbox[/] {sbx.id} [dim]· 1Claw agent[/] {sbx.oneclaw.name} [dim]· binding[/] payments")
        sbx.write("call.py", INSIDE)
        r = sbx.run("python3 call.py", timeout=120)
        result = next((json.loads(ln[7:]) for ln in r.stdout.splitlines() if ln.startswith("RESULT ")), None)
        if not result:
            raise SystemExit(f"the sandbox program failed (exit {r.exit_code}):\n{r.stdout}{r.stderr}")
        leaked = SECRET in r.stdout
        con.print(f"  [green]✓[/] the sandbox asked 1Claw to POST a charge [dim]→ upstream answered[/] {result['status']}, body {result['echoed_body']}")
        con.print(f"  [green]✓[/] the upstream API received the credential: {result['upstream_got_credential']}")
        con.print(f"  [green]✓[/] what the sandbox saw of it: [cyan]{escape(result['what_the_sandbox_sees'])}[/]")
        con.print(f"  [{'red' if leaked or result['in_env'] else 'green'}]{'✗' if leaked or result['in_env'] else '✓'}[/] "
                  f"the secret anywhere in the sandbox's env or output: {leaked or result['in_env']}")


if __name__ == "__main__":
    main()
