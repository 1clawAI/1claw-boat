/**
 * Where the starter finds its settings: the environment, then the .env named by ONECLAW_ENV_FILE (or passed as
 * `envFile`), else the nearest .env found by walking up from the working directory. A single .env at the repository
 * root serves python/, typescript/ and your own projects in it.
 *
 *   BOAT_API_KEY              from `boat api-key create <name> --preset ci` (https://boat.dev)
 *   BOAT_API_BASE             the Boat API base URL (default https://boat.dev/api/v1)
 *   ONECLAW_API_KEY           a 1Claw user API key (1ck_...), or leave it out to use a `1claw login` session
 *   ONECLAW_PARENT_AGENT_ID   written by `boat-1claw-setup`
 *   ONECLAW_VAULT_ID          written by `boat-1claw-setup`
 *   ONECLAW_BILLING           `token` when setup used --token-billing: 1Claw pays the model provider, no key in the vault
 */
import { existsSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { createClient, type OneclawClient } from "@1claw/sdk";

export const API = "https://api.1claw.co";
export const SHROUD = "https://shroud.1claw.co";
export const BOAT_API_BASE = "https://boat.dev/api/v1";
const CLI_CONFIG = join(homedir(), ".config/1claw/config.json");

export class ConfigError extends Error {}

/** For scripts: a ConfigError is a setup step to tell the user, not a crash, so print its message without a stack. */
export function reportConfigErrorsPlainly(): void {
  const plain = (e: unknown) => {
    if (e instanceof ConfigError) {
      console.error(e.message);
      process.exit(1);
    }
    throw e;
  };
  process.on("uncaughtException", plain);
  process.on("unhandledRejection", plain);
}

/**
 * A value as written after `=`: quoted ('…' or "…") is taken as is; unquoted ends at an inline ` #` comment, so
 * uncommenting `# ONECLAW_BILLING=token   # note` from .env.example gives `token`, not `token   # note`.
 */
export function dotenvValue(raw: string): string {
  const v = raw.trim();
  const q = v[0];
  if ((q === "'" || q === '"') && v.indexOf(q, 1) > 0) return v.slice(1, v.indexOf(q, 1));
  return v.split(/[ \t]#/, 1)[0].trim();
}

/** Read KEY=value lines into process.env, without overriding what is already set. */
export function loadDotenv(path = ".env"): void {
  if (!existsSync(path)) return;
  for (const raw of readFileSync(path, "utf8").split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#") || !line.includes("=")) continue;
    const i = line.indexOf("=");
    const key = line.slice(0, i).trim();
    if (process.env[key] === undefined) process.env[key] = dotenvValue(line.slice(i + 1));
  }
}

export function jwtExp(token: string): number {
  return JSON.parse(Buffer.from(token.split(".")[1], "base64url").toString()).exp;
}

/** The token `npx @1claw/cli login` stores, if it is still valid for a few minutes. */
export function cliSessionToken(): string | undefined {
  try {
    const token: string = JSON.parse(readFileSync(CLI_CONFIG, "utf8")).auth.token;
    return jwtExp(token) > Date.now() / 1000 + 120 ? token : undefined;
  } catch {
    return undefined;
  }
}

export interface Settings {
  boatApiKey: string;
  boatApiBase: string;
  oneclawApiKey?: string;
  oneclawToken?: string;
  parentAgentId?: string;
  vaultId?: string;
  /** 1Claw token billing: 1Claw pays the model provider, so there is no provider key in the vault. */
  tokenBilling?: boolean;
}

/** The nearest .env in `start` (default: the working directory) or any directory above it. */
export function findDotenv(start = process.cwd()): string | undefined {
  for (let dir = resolve(start); ; dir = dirname(dir)) {
    if (existsSync(join(dir, ".env"))) return join(dir, ".env");
    if (dirname(dir) === dir) return undefined;
  }
}

export function settingsFromEnv({ requireParent = true, envFile }: { requireParent?: boolean; envFile?: string } = {}): Settings {
  const explicit = envFile ?? process.env.ONECLAW_ENV_FILE;
  if (explicit && !existsSync(explicit)) throw new ConfigError(`No such .env file: ${explicit}`);
  const found = explicit ?? findDotenv();
  if (found) loadDotenv(found);
  const boatApiKey = process.env.BOAT_API_KEY;
  if (!boatApiKey) {
    throw new ConfigError("Set BOAT_API_KEY — run `boat api-key create boat-1claw --preset ci` and put the printed key in the environment or in .env.");
  }
  const oneclawApiKey = process.env.ONECLAW_API_KEY || undefined;
  const oneclawToken = oneclawApiKey ? undefined : cliSessionToken();
  if (!oneclawApiKey && !oneclawToken) {
    throw new ConfigError("Set ONECLAW_API_KEY (a 1ck_ user key from the 1Claw dashboard), or log in with `npx -y @1claw/cli@latest login`.");
  }
  const s: Settings = {
    boatApiKey, boatApiBase: process.env.BOAT_API_BASE || BOAT_API_BASE, oneclawApiKey, oneclawToken,
    parentAgentId: process.env.ONECLAW_PARENT_AGENT_ID, vaultId: process.env.ONECLAW_VAULT_ID,
    tokenBilling: process.env.ONECLAW_BILLING === "token",
  };
  if (requireParent && !(s.parentAgentId && s.vaultId)) {
    throw new ConfigError("Run `boat-1claw-setup` once (or reuse a parent agent + vault from another 1Claw starter): it writes ONECLAW_PARENT_AGENT_ID and ONECLAW_VAULT_ID to .env.");
  }
  return s;
}

export function oneclawClient(s: Settings): OneclawClient {
  return s.oneclawApiKey ? createClient({ baseUrl: API, apiKey: s.oneclawApiKey }) : createClient({ baseUrl: API, token: s.oneclawToken });
}
