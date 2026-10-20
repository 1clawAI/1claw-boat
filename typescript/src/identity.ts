/**
 * One 1Claw child agent per sandbox: bounded by a parent agent, its own key, a short-lived token.
 *
 * The child's API key never leaves this process. Only its token goes into the sandbox (as an environment variable),
 * and the in-sandbox helper presents it to 1Claw on each call. Deleting the child revokes that token everywhere at
 * once — the sandbox is left holding a key that answers 401.
 */
import { randomBytes } from "node:crypto";
import { API, jwtExp } from "./config.js";

export class OneClawError extends Error {
  constructor(message: string, readonly status?: number) {
    super(message);
  }
}

/** The part of the 1Claw SDK client this module uses: its authenticated HTTP layer. */
export interface OneclawHttp {
  http: { request<T>(method: string, path: string, options?: { body?: unknown }): Promise<{ data: T | null; error: { message: string } | null; meta?: { status: number } }> };
}

export interface SandboxIdentity {
  agentId: string;
  name: string;
  vaultId: string;
  /** Rides in the sandbox's env; scoped and short-lived. */
  token: string;
  /** The child's own key; stays in this process. */
  apiKey: string;
  expiresAt: number;
  policyIds: string[];
}

async function call<T>(client: OneclawHttp, method: string, path: string, what: string, body?: unknown): Promise<T> {
  const r = await client.http.request<T>(method, path, body === undefined ? undefined : { body });
  if (r.error) throw new OneClawError(`1Claw could not ${what} (${r.meta?.status ?? "?"}): ${r.error.message}`, r.meta?.status);
  return (r.data ?? {}) as T;
}

/** Exchange the child's key for a fresh token (a plain request, so it is safe to call from a refresh timer). */
export async function mintToken(agentId: string, apiKey: string): Promise<string> {
  const res = await fetch(`${API}/v1/auth/agent-token`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ agent_id: agentId, api_key: apiKey }),
  });
  if (!res.ok) throw new OneClawError(`the sandbox's agent could not sign in (${res.status}): ${(await res.text()).slice(0, 200)}`, res.status);
  return ((await res.json()) as { access_token: string }).access_token;
}

export interface IdentityOptions {
  name?: string;
  tokenTtlSeconds?: number;
  /** Vault paths the child may use. Shroud needs the model provider's key, hence the default. */
  secretPaths?: string[];
  description?: string;
}

export async function createIdentity(client: OneclawHttp, parentAgentId: string, vaultId: string, opts: IdentityOptions = {}): Promise<SandboxIdentity> {
  const d = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  const stamp = `${pad(d.getMonth() + 1)}${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}`;
  const name = opts.name ?? `boat-${stamp}-${randomBytes(2).toString("hex")}`;
  const created = await call<{ agent: { id: string }; api_key: string }>(client, "POST", `/v1/agents/${parentAgentId}/children`,
    "create the sandbox's child agent", { name, description: opts.description ?? "boat sandbox", vault_ids: [vaultId] });
  const identity: SandboxIdentity = { agentId: created.agent.id, name, vaultId, token: "", apiKey: created.api_key, expiresAt: 0, policyIds: [] };
  try {
    // The token must outlive the sandbox (no edge to refresh it), so set a generous default, capped at 1Claw's hour.
    await call(client, "PATCH", `/v1/agents/${identity.agentId}`, "set the token lifetime", { token_ttl_seconds: opts.tokenTtlSeconds ?? 900 });
    for (const path of opts.secretPaths ?? ["providers/**"]) {
      const pol = await call<{ id?: string; policy?: { id: string } }>(client, "POST", `/v1/vaults/${vaultId}/policies`, `grant ${path}`,
        { secret_path_pattern: path, principal_type: "agent", principal_id: identity.agentId, permissions: ["read"] });
      const id = pol.id ?? pol.policy?.id;
      if (id) identity.policyIds.push(id);
    }
    identity.token = await mintToken(identity.agentId, identity.apiKey);
    identity.expiresAt = jwtExp(identity.token);
  } catch (e) {
    await revokeIdentity(client, identity).catch((cleanup: Error) => {
      console.warn(`rolling back the child agent ${identity.name} also failed:`, cleanup.message);
    });
    throw e;
  }
  return identity;
}

/**
 * Delete the child agent (its token stops working at once) and the vault policies made for it.
 *
 * The SDK reports failures in the response rather than throwing, so check each one: a delete that silently failed
 * would leave the sandbox's token live until it expires. Already gone (404) counts as done. Every step is tried; the
 * failures are thrown together after.
 */
export async function revokeIdentity(client: OneclawHttp, identity: SandboxIdentity): Promise<void> {
  const paths = [`/v1/agents/${identity.agentId}`, ...identity.policyIds.map((id) => `/v1/vaults/${identity.vaultId}/policies/${id}`)];
  const failures: string[] = [];
  for (const path of paths) {
    const r = await client.http.request("DELETE", path);
    if (r.error && r.meta?.status !== 404) failures.push(`could not delete ${path} (${r.meta?.status ?? "?"}): ${r.error.message}`);
  }
  if (failures.length) throw new OneClawError(`1Claw ${failures.join("; ")}`);
}
