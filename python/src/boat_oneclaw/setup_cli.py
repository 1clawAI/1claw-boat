"""`boat-1claw-setup`: run once, after `boat ai proxy on`.

boat's AI proxy keeps the model key out of your sandboxes. This sets up the 1Claw side that covers the rest:

  - a parent agent with strict screening. Every sandbox gets a short-lived child of it, and a child can never do
    more than its parent.
  - a vault for the children to be bound to. It can stay empty: no model key goes in it, and a sandbox can read
    nothing from it unless you grant a path. (Pass --vault-id to reuse one you have.)

and writes their IDs to the nearest .env, or to ~/.config/boat-1claw/env if there is none. It uses your boat login and
your 1Claw login (`npx -y @1claw/cli@latest login`, or ONECLAW_API_KEY). No secret is asked for, printed or stored.

One switch is a person's to flip: to let sandboxes use secrets through 1Claw (`Binding`), enable Execution Intents
for the parent agent in the 1Claw dashboard. Everything else works without it.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .config import USER_ENV, ConfigError, Settings, find_dotenv, load_dotenv

STRICT = {"injection_threshold": 0.5, "context_injection_threshold": 0.5, "sanitization_mode": "block",
          "pii_policy": "redact", "enable_secret_redaction": True}


def proxy_state(settings: Settings) -> bool | None:
    """Whether boat's AI proxy is on for this account; None if this boat key may not read that."""
    if not settings.boat_api_key:
        from .sandbox import BoatCli
        return BoatCli().ai_proxy()
    try:
        from boat_sdk import ApiClient, Configuration
        from boat_sdk.api.boat_api import BoatApi
        r = BoatApi(ApiClient(Configuration(host=settings.boat_api_base, access_token=settings.boat_api_key))).get_ai_proxy()
        r = getattr(r, "actual_instance", r)
        return bool(getattr(r, "enabled", None)) if getattr(r, "enabled", None) is not None else None
    except Exception:  # noqa: BLE001  a scoped key that cannot read the setting is not a setup failure
        return None


def write_env(path: Path, values: dict[str, str]) -> None:
    lines = path.read_text().splitlines() if path.exists() else []
    lines = [ln for ln in lines if ln.split("=", 1)[0].strip() not in values]
    lines += [f"{k}={v}" for k, v in values.items()]
    path.parent.mkdir(parents=True, exist_ok=True)
    old = os.umask(0o077)
    try:
        path.write_text("\n".join(lines) + "\n")
    finally:
        os.umask(old)
    path.chmod(0o600)  # the umask only covers a new file; an existing .env holding ONECLAW_API_KEY may be world-readable


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="boat-1claw-setup", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--name", default="boat-sandboxes", help="name for the parent agent (and the vault, if one is created)")
    ap.add_argument("--vault-id", help="bind sandboxes to this existing vault instead of creating an empty one")
    ap.add_argument("--model", help="the model sandboxes call through boat's proxy (default: a small model of whichever provider boat has)")
    ap.add_argument("--env-file", help="where to write the two IDs (default: the nearest .env, else ~/.config/boat-1claw/env)")
    args = ap.parse_args(argv)

    args.env_file = args.env_file or str(find_dotenv() or USER_ENV)
    load_dotenv(args.env_file)
    try:
        settings = Settings.from_env(require_parent=False)
    except ConfigError as e:
        sys.exit(str(e))
    if settings.parent_agent_id and settings.vault_id:
        sys.exit(f"{args.env_file} already names a parent agent and vault. To start over, remove those two lines.")

    from rich.console import Console
    from rich.panel import Panel
    from rich.text import Text

    from .brand import DIM, print_banner

    con = Console()
    print_banner(con, subtitle="boat-1claw-setup · an identity for every sandbox")

    def done(what, detail=""):
        con.print(Text.assemble(("  ✓  ", "bold green"), (what, ""), (f"  {detail}" if detail else "", DIM)))

    proxy = proxy_state(settings)
    if proxy is False:
        sys.exit("boat's AI proxy is off, so sandboxes would be started with your real model keys in them.\n"
                 "Turn it on first:  boat ai proxy on")
    done("boat's AI proxy is on" if proxy else "Assuming boat's AI proxy is on",
         "sandboxes get a placeholder, not your model key" if proxy else "this boat key cannot read the setting: check with `boat ai proxy`")

    client = settings.oneclaw_client()
    made = {}

    def ok(resp, what):
        if resp.error:
            if made.get("parent"):
                client.agents.delete(made["parent"])
            if made.get("vault"):
                client.vaults.delete(made["vault"])
            sys.exit(f"Could not {what} ({resp.meta.status}): {resp.error.message}" + (" Nothing was left behind." if made else "")
                     + (" Reuse a vault you have with --vault-id." if "limit" in str(resp.error.message).lower() else ""))
        return resp.data or {}

    if args.vault_id:
        vault_id = args.vault_id
        done("Using your vault", vault_id)
    else:
        vault = ok(client.vaults.create(name=f"{args.name}-vault", description="Bound to boat sandboxes; holds no model key"), "create the vault")
        made["vault"] = vault_id = vault.get("id") or (vault.get("vault") or {}).get("id")
        done(f"Created vault {args.name}-vault", f"{vault_id} · empty")
    parent = ok(client.agents.create(name=f"{args.name}-parent", description="Parent of one short-lived child agent per boat sandbox",
                                     shroud_enabled=True, shroud_config=STRICT, intents_api_enabled=True, vault_ids=[vault_id]),
                "create the parent agent")
    made["parent"] = parent_id = (parent.get("agent") or parent)["id"]
    ok(client.agents.update(parent_id, memory_enabled=True), "turn on agent memory")
    done(f"Created parent agent {args.name}-parent", f"{parent_id} · strict screening, memory on")
    write_env(Path(args.env_file), {"ONECLAW_PARENT_AGENT_ID": parent_id, "ONECLAW_VAULT_ID": vault_id,
                                    **({"ONECLAW_MODEL": args.model} if args.model else {})})
    done(f"Wrote the IDs to {args.env_file}", "model calls go through boat's proxy")
    con.print()
    con.print(Text.assemble(("  One switch is yours: ", "bold"), ("to use secrets through 1Claw (Binding), enable ", DIM),
                            ("Execution Intents", "bold"), (f" for {args.name}-parent in the 1Claw dashboard.", DIM)))
    con.print(Panel(Text.assemble(("Ready. ", "bold green"), ("Next:  ", DIM), ("boat-1claw verify", "bold"),
                                  ("   then   ", DIM), ("boat-1claw new", "bold")),
                    border_style="green", expand=False, padding=(0, 2)))


if __name__ == "__main__":
    main()
