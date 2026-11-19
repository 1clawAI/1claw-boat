"""Where the starter finds its settings.

boat: nothing to configure. If you can run `boat new`, the starter can: it drives the `boat` command with the login you
already have. Only where there is no `boat` command (CI, a server) does it use BOAT_API_KEY and boat's SDK instead.

1Claw:
  ONECLAW_API_KEY           a 1Claw user API key (1ck_...), or leave it out to use a `1claw login` session
  ONECLAW_PARENT_AGENT_ID   written by `boat-1claw setup`
  ONECLAW_VAULT_ID          written by `boat-1claw setup`

These are read from the environment, then the .env named by ONECLAW_ENV_FILE (or the nearest .env walking up from the
working directory), then ~/.config/boat-1claw/env, which is where `boat-1claw setup` writes when there is no .env.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

API = "https://api.1claw.co"
SHROUD = "https://shroud.1claw.co"
BOAT_API_BASE = "https://boat.dev/api/v1"
CLI_CONFIG = Path.home() / ".config/1claw/config.json"
USER_ENV = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "boat-1claw" / "env"


class ConfigError(RuntimeError):
    pass


def _dotenv_value(raw: str) -> str:
    """A value as written after `=`: quoted ('…' or "…") is taken as is; unquoted ends at an inline ` #` comment, so
    uncommenting `# ONECLAW_BILLING=token   # note` from .env.example gives `token`, not `token   # note`."""
    raw = raw.strip()
    if raw[:1] in ("'", '"') and raw[0] in raw[1:]:
        return raw[1:raw.index(raw[0], 1)]
    return raw.split(" #", 1)[0].split("\t#", 1)[0].strip()


def load_dotenv(path: str | os.PathLike = ".env") -> None:
    """Read KEY=value lines into os.environ, without overriding what is already set."""
    p = Path(path)
    if not p.is_file():
        return
    for line in p.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), _dotenv_value(value))


def find_dotenv(start: str | os.PathLike | None = None) -> Path | None:
    """The nearest .env in `start` (default: the working directory) or any directory above it."""
    here = Path(start or Path.cwd()).resolve()
    for d in (here, *here.parents):
        if (d / ".env").is_file():
            return d / ".env"
    return None


def cli_session_token() -> str | None:
    """The token `npx @1claw/cli login` stores, if it is still valid for a few minutes."""
    try:
        token = json.loads(CLI_CONFIG.read_text())["auth"]["token"]
        exp = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))["exp"]
    except (OSError, KeyError, ValueError, IndexError, TypeError, AttributeError):  # TypeError: a logged-out CLI stores "auth": null
        return None
    return token if exp > time.time() + 120 else None


@dataclass
class Settings:
    boat_api_key: str | None
    boat_api_base: str
    oneclaw_api_key: str | None
    oneclaw_token: str | None
    parent_agent_id: str | None
    vault_id: str | None

    @classmethod
    def from_env(cls, require_parent: bool = True, env_file: str | os.PathLike | None = None) -> Settings:
        explicit = env_file or os.environ.get("ONECLAW_ENV_FILE")
        if explicit:
            if not Path(explicit).is_file():
                raise ConfigError(f"No such .env file: {explicit}")
            load_dotenv(explicit)
        else:
            found = find_dotenv()
            if found:
                load_dotenv(found)
        load_dotenv(USER_ENV)
        boat = os.environ.get("BOAT_API_KEY") or None
        if not boat and not shutil.which("boat"):
            raise ConfigError("No `boat` command found. Install it and sign in (`boat login`), the same as for "
                              "`boat new`. Where there is no CLI, set BOAT_API_KEY instead.")
        api_key = os.environ.get("ONECLAW_API_KEY") or None
        token = None if api_key else cli_session_token()
        if not (api_key or token):
            raise ConfigError("Set ONECLAW_API_KEY (a 1ck_ user key from the 1Claw dashboard), "
                              "or log in with `npx -y @1claw/cli@latest login`.")
        s = cls(boat, os.environ.get("BOAT_API_BASE", BOAT_API_BASE), api_key, token,
                os.environ.get("ONECLAW_PARENT_AGENT_ID"), os.environ.get("ONECLAW_VAULT_ID"))
        if require_parent and not (s.parent_agent_id and s.vault_id):
            raise ConfigError("Run `boat-1claw setup` once: it creates the parent agent your sandboxes are children of.")
        return s

    def oneclaw_client(self):
        from oneclaw import create_client

        return create_client(api_key=self.oneclaw_api_key) if self.oneclaw_api_key else create_client(token=self.oneclaw_token)
