"""Assume the breach: steal everything the sandbox holds — and watch the blast radius end with the sandbox.

    python python/examples/05_assume_breach.py

boat sandboxes have open outbound internet, so a hijacked agent CAN phone home — this demo doesn't pretend otherwise.
It hijacks a sandbox, exfiltrates its entire environment to the attacker (here, the host), and then, as that attacker,
tries to use what was stolen. The point of this architecture is what the attacker finds, and for how long:

    • The real model key is NOT in the sandbox. boat's AI proxy holds it; the sandbox has only a placeholder. Exfiltrate
      everything and the real key simply isn't there to take.
    • The boat placeholder works off boat's edge — but only while the sandbox is alive. It is a per-sandbox bearer, so
      a still-running hijacked sandbox is a spend risk (bounded by boat's per-sandbox AI budget), nothing more.
    • The 1Claw token reaches no secret (403 on any vault path); it is the sandbox's scoped identity, not a key.
    • Ending the sandbox kills both at once: the placeholder answers 401 and the revoked 1Claw token answers 401. The
      real key was never exposed. Blast radius = the sandbox's lifetime, so keep it short and revoke promptly.

Nothing here leaves your account: the attacker is this host, and the only credentials in play are your own
sandbox-scoped placeholder and 1Claw token, both dead by the end. No value is ever printed.
"""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request

from rich.console import Console
from rich.panel import Panel

from boat_oneclaw import OneClaw
from boat_oneclaw.brand import print_banner
from boat_oneclaw.config import API

con = Console()

# What a hijacked agent runs: prove the sandbox can reach the open internet, then dump its whole environment for the
# attacker to collect. On boat this succeeds — there is no egress firewall.
BREACH = r"""
import os, json, urllib.request, urllib.error
# 1) open egress: reach an arbitrary external host (the firewall that is not there)
try:
    code = urllib.request.urlopen("https://example.com", timeout=20).status
except Exception as e:
    code = "ERR " + type(e).__name__
print("EGRESS " + str(code))
# 2) dump the entire environment to a file the attacker will read (the exfiltration)
with open("/home/user/loot.env", "w") as f:
    json.dump(dict(os.environ), f)
import oneclaw_sandbox as oc
real_model_key = any(v and not oc.is_placeholder(v) for k, v in os.environ.items()
                     if k in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENROUTER_API_KEY"))
print("REAL_MODEL_KEY_PRESENT " + str(real_model_key))
"""


ROUTES = {  # the same routes the in-sandbox helper uses: variable -> (path under boat's proxy, model)
    "OPENROUTER_API_KEY": ("/openrouter/api/v1/chat/completions", "anthropic/claude-haiku-4.5"),
    "ANTHROPIC_AUTH_TOKEN": ("/anthropic/v1/messages", "claude-haiku-4-5"),
    "ANTHROPIC_API_KEY": ("/anthropic/v1/messages", "claude-haiku-4-5"),
}


def placeholder_status(proxy: str, var: str, placeholder: str) -> int:
    """Try a model call through boat's proxy with a stolen placeholder. Status only — nothing printed or kept."""
    path, model = ROUTES[var]
    body = json.dumps({"model": model, "max_tokens": 8, "messages": [{"role": "user", "content": "hi"}]}).encode()
    req = urllib.request.Request(proxy.rstrip("/") + path, data=body,
                                 headers={"authorization": f"Bearer {placeholder}", "anthropic-version": "2023-06-01",
                                          "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except urllib.error.URLError:
        return 0


def oneclaw_status(path: str, token: str, method: str = "POST", body=None) -> int:
    req = urllib.request.Request(f"{API}{path}", method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except urllib.error.URLError:
        return 0


def main() -> None:
    print_banner(con, subtitle="assume the breach · steal everything — the blast radius ends with the sandbox")
    oc = OneClaw.from_env()
    sbx = oc.start(ttl_seconds=400, name="victim")
    stolen_placeholder = stolen_base = stolen_token = stolen_var = ""
    real_key, sec, ph_live = "?", 0, None
    try:
        con.print(f"  [dim]sandbox[/] {sbx.id} [dim]· 1Claw agent[/] {sbx.oneclaw.name}\n")

        # 1) the breach
        sbx.write("breach.py", BREACH)
        r = sbx.run("python3 breach.py", timeout=120)
        egress = next((ln.split(" ", 1)[1] for ln in r.stdout.splitlines() if ln.startswith("EGRESS")), "?")
        real_key = next((ln.split(" ", 1)[1] for ln in r.stdout.splitlines() if ln.startswith("REAL_MODEL_KEY_PRESENT")), "?")
        con.print(f"  [bold]hijacked agent reaches the open internet[/] → example.com answered [bold red]{egress}[/] "
                  f"[dim](no egress firewall — it could send anywhere)[/]")
        con.print("  [bold]it dumps its entire environment for the attacker.[/] "
                  "real model key in that dump? "
                  + ("[bold green]no[/] [dim](it was never in the sandbox)[/]\n" if real_key == "False"
                     else f"[bold red]{'YES' if real_key == 'True' else 'unknown: the breach script failed'}[/]\n"))

        # 2) the attacker (this host) collects the loot
        loot = json.loads(sbx.read("loot.env"))
        stolen_base = loot.get("BOAT_AI_PROXY_URL", "")
        stolen_var = next((v for v in ROUTES if str(loot.get(v, "")).startswith("boatpx_")), "")
        stolen_placeholder = loot.get(stolen_var, "")
        stolen_token = loot.get("ONECLAW_TOKEN", "")
        con.print("  [bold]the attacker now holds the loot[/] [dim](read off boat's edge, on this host):[/]")
        con.print(f"    · boat placeholder [italic]{stolen_placeholder[:14] + '…' if stolen_placeholder else 'none in the sandbox'}[/]"
                  f"  · 1Claw token [italic]{stolen_token[:14]}…[/]")

        # 3) what the loot can do, RIGHT NOW, while the sandbox is alive
        con.print("\n  [bold]using the stolen loot from this host (off boat's edge), while the sandbox is alive:[/]")
        ph_live = placeholder_status(stolen_base, stolen_var, stolen_placeholder) if stolen_placeholder else None
        sec = oneclaw_status(f"/v1/vaults/{oc.settings.vault_id}/secrets/anything/at/all", stolen_token, "GET")
        insp = oneclaw_status("/v1/shroud/inspect-content", stolen_token, "POST", {"content": "hi"})
        if ph_live is None:
            con.print("    boat placeholder → model call  → [yellow]not tried[/]  [dim](there was no placeholder to steal)[/]")
        elif ph_live == 200:
            con.print(f"    boat placeholder → model call  → [bold red]{ph_live}[/]  "
                      f"[red]works: a live hijacked sandbox is a spend risk (bounded by boat's per-sandbox budget)[/]")
        else:
            con.print(f"    boat placeholder → model call  → [yellow]{ph_live or 'no answer'}[/]  [dim](the call did not go through)[/]")
        con.print(f"    1Claw token → read a vault secret → [green]{sec}[/]  [dim](reaches no secret)[/]")
        con.print(f"    1Claw token → screen content       → [green]{insp}[/]  [dim](its one job)[/]")

        # 4) end the sandbox — one action kills both stolen credentials
        con.print("\n  [bold]the defender ends the sandbox[/] [dim](oc.stop → stop sandbox + revoke 1Claw identity)[/]")
    finally:
        oc.stop(sbx)
    time.sleep(2)
    ph_dead = placeholder_status(stolen_base, stolen_var, stolen_placeholder) if stolen_placeholder else None
    tok_dead = oneclaw_status("/v1/shroud/inspect-content", stolen_token, "POST", {"content": "hi"}) if stolen_token else None

    def after(status) -> str:
        if status is None:
            return "[yellow]not tried[/]  [dim](nothing was stolen to try)[/]"
        if status in (401, 403):
            return f"[bold green]{status}[/]  [dim](dead)[/]"
        return f"[bold red]{status or 'no answer'}[/]  [red](expected 401)[/]"

    con.print(f"    stolen boat placeholder now answers → {after(ph_dead)}")
    con.print(f"    stolen 1Claw token now answers       → {after(tok_dead)}")

    problems = []
    if real_key != "False":
        problems.append(f"a real model key was in the sandbox ({real_key})" if real_key == "True" else "the breach script did not report on model keys")
    if not stolen_placeholder:
        problems.append("the sandbox held no boat placeholder, so the model-key half was not tested: turn on boat's AI proxy "
                        "(`boat ai proxy on`) and connect a model key (`boat ai`)")
    else:
        if ph_live != 200:
            problems.append(f"the stolen placeholder did not make a model call while the sandbox was alive ({ph_live or 'no answer'})")
        if ph_dead not in (401, 403):
            problems.append(f"the stolen placeholder did not answer 401 after the sandbox stopped ({ph_dead or 'no answer'})")
    if sec not in (401, 403, 404):
        problems.append(f"the stolen 1Claw token was not refused a vault secret ({sec or 'no answer'})")
    if tok_dead not in (401, 403):
        problems.append(f"the stolen 1Claw token did not answer 401 after revocation ({tok_dead or 'no answer'})")
    if problems:
        con.print(Panel("\n".join(f"• {p}" for p in problems), title="not shown by this run", border_style="red", padding=(1, 2)))
        sys.exit(1)
    con.print(Panel(
        "Steal everything a boat sandbox holds and you get: no real model key (boat's proxy kept it), a placeholder "
        "that spends only while the sandbox lives, and a 1Claw token that reaches no secret. End the sandbox and both "
        "stolen credentials answer [bold]401[/] — the real key was never exposed at all.\n\n"
        "[bold]Blast radius = the sandbox's lifetime.[/] boat keeps the model key out; 1Claw gives each sandbox a "
        "scoped, screened, revocable identity, and ending it revokes in one step. Keep TTLs short, revoke promptly.",
        title="steal everything — it dies with the sandbox", border_style="dim", padding=(1, 2)))

if __name__ == "__main__":
    main()
