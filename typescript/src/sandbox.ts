/**
 * boat.dev sandboxes that hold no model keys: each gets its own short-lived, scoped 1Claw identity.
 *
 *   import { OneClaw } from "boat-oneclaw";
 *   const oc = OneClaw.fromEnv();
 *   await oc.withSandbox(async (sbx) => {
 *     const r = await sbx.run("python3 -c 'import oneclaw_sandbox as oc; print(oc.chat(\"hi\"))'");
 *     console.log(r.stdout);
 *   });
 *   // on exit: the 1Claw agent is deleted (its token revoked) and the boat sandbox is stopped
 *
 * boat sandboxes have open outbound internet and no per-sandbox egress control, so the 1Claw token rides inside the
 * sandbox (an env var) rather than being added at the network layer. It is short-lived, scoped and revocable, and
 * Shroud still holds the model-provider key, so there is no long-lived model key in the sandbox.
 */
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { BoatApi, Configuration, execCommand, streamCommand, waitUntilReady, writeText, readText } from "@boatdev/sdk";
import { oneclawClient, settingsFromEnv, type Settings } from "./config.js";
import { createIdentity, revokeIdentity, type OneclawHttp, type SandboxIdentity } from "./identity.js";

export const HELPER_DIR = "/home/user/.oneclaw";
const HELPER = join(dirname(fileURLToPath(import.meta.url)), "inside", "oneclaw_sandbox.py");

export interface RunResult {
  exitCode: number;
  stdout: string;
  stderr: string;
}

export interface SandboxOptions {
  /** Sandbox lifetime in seconds before boat auto-stops it. */
  ttlSeconds?: number;
  /** 1Claw token lifetime; defaults to cover the sandbox (there is no edge to refresh it), capped at 3600. */
  tokenTtlSeconds?: number;
  type?: "small" | "default" | "large" | "xlarge";
  /** Vault paths the child may read. Defaults to providers/**, or to none under 1Claw token billing. */
  secretPaths?: string[];
  name?: string;
  envs?: Record<string, string>;
  installHelper?: boolean;
  setupScript?: string;
}

export class Sandbox {
  constructor(private boat: BoatApi, readonly id: string, readonly oneclaw: SandboxIdentity) {}

  /** Write a text file (path relative to /home/user). */
  async write(path: string, content: string): Promise<void> {
    await writeText(this.boat, this.id, path, content);
  }

  async read(path: string): Promise<string> {
    return readText(this.boat, this.id, path);
  }

  /** Run a command. With `onStdout`, stream output as it arrives; otherwise wait for the result. */
  async run(command: string, opts: { timeout?: number; cwd?: string; onStdout?: (chunk: string) => void } = {}): Promise<RunResult> {
    const timeoutSeconds = Math.min(opts.timeout ?? 600, 600);
    if (!opts.onStdout) {
      const r = (await execCommand(this.boat, this.id, command, opts.cwd, timeoutSeconds)) as { exitCode?: number; stdout?: string; stderr?: string };
      return { exitCode: r.exitCode ?? 0, stdout: r.stdout ?? "", stderr: r.stderr ?? "" };
    }
    let stdout = "";
    let exitCode = 0;
    for await (const frame of streamCommand(this.boat, this.id, command, { cwd: opts.cwd, timeoutSeconds })) {
      const f = frame as { type?: string; data?: string; exitCode?: number };
      if (f.type === "stdout" || f.type === "stderr") {
        const data = String(f.data ?? "");
        stdout += data;
        opts.onStdout(data);
      } else if (f.type === "exit") {
        exitCode = Number(f.exitCode ?? 0);
      }
    }
    return { exitCode, stdout, stderr: "" };
  }
}

export class OneClaw {
  readonly client: OneclawHttp;
  private boat: BoatApi;
  private live = new Map<string, SandboxIdentity>();

  constructor(readonly settings: Settings, client?: OneclawHttp) {
    this.client = client ?? (oneclawClient(settings) as unknown as OneclawHttp);
    this.boat = new BoatApi(new Configuration({ basePath: settings.boatApiBase, accessToken: settings.boatApiKey }));
  }

  static fromEnv(envFile?: string): OneClaw {
    return new OneClaw(settingsFromEnv({ envFile }));
  }

  async start(opts: SandboxOptions = {}): Promise<Sandbox> {
    const s = this.settings;
    const ttlSeconds = opts.ttlSeconds ?? 600;
    const secretPaths = opts.secretPaths ?? (s.tokenBilling ? [] : ["providers/**"]);
    const tokenTtl = opts.tokenTtlSeconds ?? Math.min(Math.max(ttlSeconds, 300), 3600);
    const identity = await createIdentity(this.client, s.parentAgentId!, s.vaultId!, { name: opts.name, tokenTtlSeconds: tokenTtl, secretPaths });
    const env: Record<string, string> = { ONECLAW_TOKEN: identity.token, ONECLAW_AGENT_ID: identity.agentId };
    for (const k of ["ONECLAW_PROVIDER", "ONECLAW_MODEL"]) if (process.env[k]) env[k] = process.env[k]!;
    Object.assign(env, opts.envs);
    const installHelper = opts.installHelper !== false;
    if (installHelper) env.PYTHONPATH = HELPER_DIR + (env.PYTHONPATH ? `:${env.PYTHONPATH}` : "");

    let sandboxId: string | undefined;
    try {
      const created = (await this.boat.create({ ttlSeconds, env, type: opts.type ?? "default", setupScript: opts.setupScript })) as { sandbox: { id: string } };
      sandboxId = created.sandbox.id;
      await waitUntilReady(this.boat, sandboxId);
      if (installHelper) {
        await execCommand(this.boat, sandboxId, `mkdir -p ${HELPER_DIR}`, undefined, 30);
        await writeText(this.boat, sandboxId, `${HELPER_DIR.replace("/home/user/", "")}/oneclaw_sandbox.py`, readFileSync(HELPER, "utf8"));
      }
    } catch (e) {
      await this.cleanup(sandboxId, identity);
      throw e;
    }
    this.live.set(sandboxId, identity);
    return new Sandbox(this.boat, sandboxId, identity);
  }

  /** Run `fn` with a sandbox, then stop and revoke it even if `fn` throws. */
  async withSandbox<T>(fn: (sbx: Sandbox) => Promise<T>, opts: SandboxOptions = {}): Promise<T> {
    const sbx = await this.start(opts);
    try {
      return await fn(sbx);
    } finally {
      await this.stop(sbx);
    }
  }

  /** Stop the sandbox and revoke its identity. Safe to call twice. */
  async stop(sbx: Sandbox): Promise<void> {
    const identity = this.live.get(sbx.id);
    if (!identity) return;
    this.live.delete(sbx.id);
    await this.cleanup(sbx.id, identity);
  }

  private async cleanup(sandboxId: string | undefined, identity: SandboxIdentity): Promise<void> {
    const steps: Array<() => Promise<unknown>> = [
      async () => sandboxId && this.boat.stop({ sandboxId }),
      async () => revokeIdentity(this.client, identity),
    ];
    for (const step of steps) {
      try {
        await step();
      } catch (e) {
        console.warn(`cleanup step failed for ${identity.name}:`, (e as Error).message);
      }
    }
  }
}
