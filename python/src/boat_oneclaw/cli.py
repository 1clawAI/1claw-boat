"""`boat-1claw`: `boat new`, with a 1Claw identity. A sandbox your agent can work in without holding a key.

    boat-1claw new --bind payments=https://api.stripe.com@STRIPE_KEY     start one; prints its id
    boat-1claw new --count 4 --bind ...                                  a fleet, each its own identity
    boat prompt <id> --provider claude "…"                               give an agent a task in it
    boat-1claw list                                                      the ones you started
    boat-1claw down <id> | --all                                         stop and revoke

`new` takes every flag `boat new` takes (--environment, --from, --type, --no-env, --host, --json ...) and uses the same
boat login, so there is no boat key to set. It adds one thing: the sandbox is its own short-lived 1Claw agent. Each
--bind NAME=URL@VAR takes the secret from the variable VAR on this machine and hands it to 1Claw, not to the sandbox:
inside, `oc call NAME /path` or any HTTP client at $NAME_BASE_URL reaches that API, and 1Claw adds the credential.
The sandbox gets the `oc` command and an AGENTS.md / CLAUDE.md telling a coding agent how to work this way.

Also: `boat-1claw setup` (once), `boat-1claw verify` (live checks) and `boat-1claw demo` (a fleet of agents, live).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .config import ConfigError, find_dotenv, load_dotenv
from .identity import Binding, OneClawError, SandboxIdentity
from .sandbox import BoatError, OneClaw

STATE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "boat-1claw" / "sandboxes.json"


def parse_bind(spec: str) -> Binding:
    """NAME=URL@VAR -> a Binding whose secret is read from VAR here. The secret never appears on the command line."""
    name, sep, rest = spec.partition("=")
    url, at, var = rest.rpartition("@")
    if not (sep and at and name and url.startswith("http") and var):
        raise ConfigError(f"--bind {spec!r}: expected NAME=URL@VAR, for example payments=https://api.stripe.com@STRIPE_KEY")
    secret = os.environ.get(var)
    if not secret:
        raise ConfigError(f"--bind {name}: {var} is not set in this shell or in .env")
    return Binding(name, url, secret)


def _state() -> dict:
    try:
        return json.loads(STATE.read_text())
    except (OSError, ValueError):
        return {}


def _save(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=1))


def _start(oc, args, bindings, n):
    name = f"{args.name}-{n + 1}" if args.name and args.count > 1 else args.name
    for attempt in range(4):
        try:
            return oc.start(ttl_seconds=args.ttl, name=name, bindings=bindings, boat_args=args.boat_args)
        except (BoatError, OneClawError) as e:  # a burst can meet boat's capacity or 1Claw's rate limit: wait, retry
            if attempt == 3 or not any(c in str(e) for c in ("429", "503", "capacity", "rate")):
                raise
            time.sleep(2 * (attempt + 1))


def new(args) -> int:
    found = find_dotenv()
    if found:
        load_dotenv(found)
    bindings = [parse_bind(b) for b in args.bind]
    oc = OneClaw.from_env()
    as_json = "--json" in args.boat_args
    args.boat_args = [a for a in args.boat_args if a != "--json"]
    started, failed = [], []
    with ThreadPoolExecutor(max_workers=min(args.count, 8)) as pool:
        for fut in [pool.submit(_start, oc, args, bindings, n) for n in range(args.count)]:
            try:
                started.append(fut.result())
            except (BoatError, OneClawError) as e:
                failed.append(str(e))
    state = _state()
    for sbx in started:
        state[sbx.id] = {"agent": sbx.oneclaw.agent_id, "name": sbx.oneclaw.name, "vault": sbx.oneclaw.vault_id,
                         "bindings": [b.name for b in bindings]}
    _save(state)
    for e in failed:
        print(f"boat-1claw: {e}", file=sys.stderr)
    if as_json:
        for sbx in started:
            print(json.dumps({"id": sbx.id, "agent": sbx.oneclaw.name, "bindings": [b.name for b in bindings]}))
        return 1 if failed else 0
    for sbx in started:
        print(f"✓ sandbox {sbx.id} is up as 1Claw agent {sbx.oneclaw.name}")
    if not started:
        return 1
    print("✓ model calls go through boat's AI proxy; no model key is in " + ("it" if len(started) == 1 else "them"))
    for b in bindings:
        print(f"✓ {b.name}: reachable at {b.base_url} through 1Claw; the secret stayed out")
    one = started[0].id
    print(f"\n  give an agent a task:  boat prompt {one} --provider claude \"…\"")
    print(f"  look around:           boat ssh {one}        (try: oc whoami)")
    print("  when done:             boat-1claw down " + (one if len(started) == 1 else "--all"))
    if args.ttl > 3600:
        print("\n  note: a 1Claw token lives an hour at most, so bindings and screening stop after that.")
    return 1 if failed else 0


def down(args) -> int:
    state = _state()
    ids = list(state) if args.all else args.ids
    if not ids:
        print("Nothing to stop. Pass a sandbox id, or --all.")
        return 1
    oc = OneClaw.from_env()
    for sid in ids:
        st = state.get(sid)
        if not st:
            print(f"✗ {sid}: not started by boat-1claw on this machine (stop it with `boat stop {sid}`)")
            continue
        oc._cleanup(sid, SandboxIdentity(st["agent"], st["name"], st["vault"], token="", api_key=""))
        state.pop(sid)
        _save(state)
        print(f"✓ stopped {sid} and revoked {st['name']}: its token and bindings are gone")
    return 0


def listing(_args) -> int:
    state = _state()
    for sid, st in state.items():
        print(f"{sid}  {st['name']}  bindings: {', '.join(st.get('bindings') or []) or 'none'}")
    if not state:
        print("No sandboxes started by boat-1claw on this machine.")
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["setup"]:
        from .setup_cli import main as setup
        return setup(argv[1:]) or 0
    if argv[:1] == ["verify"]:
        from .verify import main as verify
        return verify(argv[1:]) or 0
    if argv[:1] == ["demo"]:
        from .demo import main as demo
        return demo(argv[1:]) or 0
    ap = argparse.ArgumentParser(prog="boat-1claw", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    u = sub.add_parser("new", aliases=["up"], allow_abbrev=False,
                       help="boat new, with a 1Claw identity. Takes every `boat new` flag.",
                       epilog="Any other flag is passed to `boat new` as is: --environment, --from, --type, --no-env, "
                              "--host, --json ... (see `boat new --help`).")
    u.add_argument("--bind", action="append", default=[], metavar="NAME=URL@VAR",
                   help="an API the sandbox may call through 1Claw; the secret is read from VAR here. Repeatable.")
    u.add_argument("--count", type=int, default=1, help="start this many, each with its own identity")
    u.add_argument("--ttl", type=int, default=3600, help="seconds the sandbox may live (default 3600)")
    u.add_argument("--name", help="a name for the sandbox and its 1Claw agent")
    d = sub.add_parser("down", help="stop a sandbox and revoke its identity")
    d.add_argument("ids", nargs="*")
    d.add_argument("--all", action="store_true")
    sub.add_parser("list", help="sandboxes started here")
    sub.add_parser("setup", help="run once: the parent agent for your sandboxes")
    sub.add_parser("verify", help="live checks in a real sandbox")
    sub.add_parser("demo", help="four sandboxes, four coding agents, one live board, no keys")
    args, rest = ap.parse_known_args(argv)
    if args.cmd in ("new", "up"):
        args.boat_args = rest
    elif rest:
        ap.error(f"unrecognized arguments: {' '.join(rest)}")
    try:
        return {"new": new, "up": new, "down": down, "list": listing}[args.cmd](args)
    except (ConfigError, BoatError, OneClawError) as e:
        print(f"boat-1claw: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
