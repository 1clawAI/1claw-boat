"""One 1Claw child agent per sandbox: bounded by a parent agent, its own key, a short-lived token.

The child's API key never leaves this process. Only its token goes into the sandbox (as an environment variable the
boat machine holds for its lifetime), and the in-sandbox helper presents it to 1Claw on each call. Deleting the child
revokes that token everywhere at once — the sandbox is left holding a key that answers 401.
"""
from __future__ import annotations

import base64
import json
import secrets
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from .config import API


class OneClawError(RuntimeError):
    pass


def _check(resp, what):
    if resp.error:
        raise OneClawError(f"1Claw could not {what} ({resp.meta.status}): {resp.error.message}")
    return resp.data or {}


@dataclass
class SandboxIdentity:
    """The 1Claw agent one sandbox acts as. `token` rides in the sandbox's env; `api_key` stays on the host."""

    agent_id: str
    name: str
    vault_id: str
    token: str = field(repr=False)
    api_key: str = field(repr=False)
    expires_at: float = 0.0
    policy_ids: list[str] = field(default_factory=list)

    @property
    def seconds_left(self) -> int:
        return max(0, int(self.expires_at - time.time()))


def _token_exp(token: str) -> float:
    return float(json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))["exp"])


def mint_token(agent_id: str, api_key: str) -> str:
    """Exchange the child's key for a fresh token (no SDK client state involved, so it is safe from threads)."""
    req = urllib.request.Request(f"{API}/v1/auth/agent-token", method="POST",
                                 data=json.dumps({"agent_id": agent_id, "api_key": api_key}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())["access_token"]
    except urllib.error.HTTPError as e:
        raise OneClawError(f"the sandbox's agent could not sign in ({e.code}): {e.read()[:200].decode(errors='replace')}") from None


def create_identity(client, parent_agent_id: str, vault_id: str, *, name: str | None = None,
                    token_ttl_seconds: int = 900, secret_paths: tuple[str, ...] = ("providers/**",),
                    description: str = "", memory_enabled: bool = False,
                    memory_namespaces: list[str] | None = None) -> SandboxIdentity:
    """Create a child agent for one sandbox.

    `secret_paths` are the vault paths the child may use. Shroud needs the model provider's key, so the default is
    `providers/**`; give the child nothing else unless the sandbox needs it. The token lives `token_ttl_seconds`
    (default 15 minutes) — set it to cover the sandbox's life, since there is no edge to refresh it. `memory_enabled`
    gives the child durable 1Claw memory; `memory_namespaces` restricts it to the given namespaces."""
    name = name or f"boat-{time.strftime('%m%d-%H%M%S')}-{secrets.token_hex(2)}"
    created = _check(client.agents.create_child(parent_agent_id, name, description=description or "boat sandbox",
                                                vault_ids=[vault_id]), "create the sandbox's child agent")
    agent_id, api_key = created["agent"]["id"], created["api_key"]
    identity = SandboxIdentity(agent_id, name, vault_id, token="", api_key=api_key)
    try:
        # A child's token lifetime (and memory, if the caller wants it) can only be set after it exists.
        update = {"token_ttl_seconds": token_ttl_seconds}
        if memory_enabled:
            update["memory_enabled"] = True
        if memory_namespaces is not None:
            update["memory_namespace_allowlist"] = memory_namespaces
        _check(client.agents.update(agent_id, **update), "set the token lifetime")
        for path in secret_paths:
            pol = _check(client.policies.create(vault_id, principal_type="agent", principal_id=agent_id,
                                                secret_path_pattern=path, permissions=["read"]), f"grant {path}")
            identity.policy_ids.append(pol.get("id") or (pol.get("policy") or {}).get("id"))
        identity.token = mint_token(agent_id, api_key)
        identity.expires_at = _token_exp(identity.token)
    except Exception as e:
        try:
            revoke_identity(client, identity)
        except OneClawError as cleanup:  # report the original failure, with the cleanup failure attached
            e.add_note(f"rolling back the child agent also failed: {cleanup}") if hasattr(e, "add_note") else None
        raise
    return identity


def revoke_identity(client, identity: SandboxIdentity) -> None:
    """Delete the child agent (its token stops working at once) and the vault policies made for it.

    The SDK reports failures in the response rather than raising, so check each one: a delete that silently failed
    would leave the sandbox's token live until it expires. Already gone (404) counts as done. Every step is tried;
    the first failure is raised after."""
    failures = []
    steps = [(f"delete agent {identity.agent_id}", lambda: client.agents.delete(identity.agent_id))]
    steps += [(f"delete policy {pid}", lambda pid=pid: client.policies.delete(identity.vault_id, pid))
              for pid in identity.policy_ids if pid]
    for what, step in steps:
        resp = step()
        if resp is not None and getattr(resp, "error", None) and getattr(resp.meta, "status", None) != 404:
            failures.append(f"could not {what} ({resp.meta.status}): {resp.error.message}")
    if failures:
        raise OneClawError("1Claw " + "; ".join(failures))
