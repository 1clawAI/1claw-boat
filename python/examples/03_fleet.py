"""A fleet of boat sandboxes, each its own 1Claw agent — then fire one and watch only its token die.

    python python/examples/03_fleet.py

Starts several sandboxes in parallel. Each is its own 1Claw child agent with no real model key (boat's proxy holds
it); each does a tiny job through boat's proxy. Then one is offboarded: its token answers 401 while the rest keep
answering 200. One identity per sandbox means revocation is per sandbox.
"""
import concurrent.futures as cf
import json
import threading
import urllib.error
import urllib.request

from rich.console import Console
from rich.markup import escape

from boat_oneclaw import OneClaw
from boat_oneclaw.brand import print_banner
from boat_oneclaw.config import API

con = Console()
# Two keeps it inside the boat free trial's "2 concurrent sandboxes" cap; raise it on a paid plan (100+ concurrent).
TOPICS = ["sandboxed agents", "short-lived credentials"]

PROBE = r"""
import json, os, re, oneclaw_sandbox as oc
topic = open("topic.txt").read().strip()
PLACEHOLDER = {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "OPENROUTER_API_KEY"}
keys = sorted(k for k in os.environ
              if re.search(r'OPENROUTER|OPENAI|ANTHROPIC|GEMINI|GOOGLE|_API_KEY|SECRET|PASSWORD', k, re.I)
              and os.environ[k] and k not in PLACEHOLDER)
reply = oc.chat("In 8 words or fewer, give one upside of " + topic + ".", max_tokens=200).strip()
print("RESULT " + json.dumps({"real_model_keys": keys, "reply": reply}))
"""


def status_from_outside(token: str) -> int:
    req = urllib.request.Request(f"{API}/v1/shroud/inspect-content", method="POST", data=b'{"content":"hello"}',
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def main():
    print_banner(con, subtitle="example · a fleet of agents, one identity each")
    oc = OneClaw.from_env()
    crew: list = []
    lock = threading.Lock()

    def hire_and_work(topic: str):
        sbx = oc.start(ttl_seconds=300)
        with lock:                       # track it the moment it exists, so a later failure still cleans it up
            crew.append(sbx)
        sbx.write("topic.txt", topic)
        sbx.write("probe.py", PROBE)
        r = sbx.run("python3 probe.py", timeout=300)
        result = {}
        for line in r.stdout.splitlines():
            if line.startswith("RESULT "):
                result = json.loads(line[7:])
        if not result:
            raise RuntimeError(f"{sbx.oneclaw.name}'s job failed (exit {r.exit_code}):\n{r.stdout}{r.stderr}")
        return sbx, topic, result

    try:
        with cf.ThreadPoolExecutor(max_workers=len(TOPICS)) as pool:
            done = list(pool.map(hire_and_work, TOPICS))
        con.print("  [bold]the fleet[/]")
        for sbx, _topic, result in done:
            keys = result.get("real_model_keys", [])
            mark = "[green]no real key[/]" if not keys else f"[bold red]{', '.join(keys)}[/]"
            con.print(f"  [dim]·[/] {sbx.oneclaw.name} [dim]([/]{mark}[dim])[/] [italic]{escape(result.get('reply', '(none)'))}[/]")

        if len(crew) > 1:
            fired, kept = crew[0], crew[1]
            con.print("\n  [bold]offboarding[/] [dim](revocation is per identity)[/]")
            oc.stop(fired)
            crew.remove(fired)
            con.print(f"  [dim]fired[/] {fired.oneclaw.name}: token now answers [bold red]{status_from_outside(fired.oneclaw.token)}[/] [dim](revoked)[/]")
            con.print(f"  [dim]still employed[/] {kept.oneclaw.name}: token answers [green]{status_from_outside(kept.oneclaw.token)}[/]")
    finally:
        for sbx in crew:
            oc.stop(sbx)


if __name__ == "__main__":
    main()
