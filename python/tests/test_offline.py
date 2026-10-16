"""Offline tests: no boat, no 1Claw, no network. They pin the wiring the live examples depend on."""
import base64
import json
import time
from pathlib import Path

import pytest

from boat_oneclaw import config, identity
from boat_oneclaw.identity import OneClawError, SandboxIdentity, create_identity
from boat_oneclaw.sandbox import HELPER, OneClaw


def jwt(exp: float) -> str:
    payload = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).rstrip(b"=").decode()
    return f"x.{payload}.y"


# ── config ──────────────────────────────────────────────────────────────────────────────────────

def test_find_and_load_dotenv(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("BOAT_API_KEY=boat_test\nONECLAW_API_KEY=1ck_test\n")
    monkeypatch.chdir(tmp_path)
    assert config.find_dotenv() == env
    monkeypatch.delenv("BOAT_API_KEY", raising=False)
    config.load_dotenv(env)
    assert config.os.environ["BOAT_API_KEY"] == "boat_test"


def test_from_env_requires_boat_key(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # no .env here
    for k in ("BOAT_API_KEY", "ONECLAW_API_KEY", "ONECLAW_PARENT_AGENT_ID", "ONECLAW_VAULT_ID", "ONECLAW_ENV_FILE"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(config.ConfigError, match="BOAT_API_KEY"):
        config.Settings.from_env()


def test_from_env_needs_parent_and_vault(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BOAT_API_KEY", "boat_test")
    monkeypatch.setenv("ONECLAW_API_KEY", "1ck_test")
    for k in ("ONECLAW_PARENT_AGENT_ID", "ONECLAW_VAULT_ID", "ONECLAW_ENV_FILE"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(config.ConfigError, match="boat-1claw-setup"):
        config.Settings.from_env()


# ── identity ────────────────────────────────────────────────────────────────────────────────────

def test_token_exp_and_seconds_left():
    soon = time.time() + 300
    ident = SandboxIdentity("a", "n", "v", token=jwt(soon), api_key="k", expires_at=soon)
    assert identity._token_exp(ident.token) == pytest.approx(soon)
    assert 250 <= ident.seconds_left <= 300


class _Resp:
    def __init__(self, data=None, error=None, status=200):
        self.data, self.error = data, error
        self.meta = type("M", (), {"status": status})


class _Err:
    message = "boom"


class FakeAgents:
    def __init__(self):
        self.deleted = []

    def create_child(self, parent, name, description="", vault_ids=None):
        return _Resp({"agent": {"id": "child-1"}, "api_key": "key-1"})

    def update(self, agent_id, **kw):
        return _Resp({})

    def delete(self, agent_id):
        self.deleted.append(agent_id)
        return _Resp({})


class FakePolicies:
    def __init__(self, fail=False):
        self.fail, self.deleted = fail, []

    def create(self, vault, **kw):
        return _Resp(None, _Err()) if self.fail else _Resp({"id": "pol-1"})

    def delete(self, vault, pid):
        self.deleted.append(pid)
        return _Resp({})


class FakeClient:
    def __init__(self, fail_policy=False):
        self.agents = FakeAgents()
        self.policies = FakePolicies(fail_policy)


def test_create_identity_happy(monkeypatch):
    monkeypatch.setattr(identity, "mint_token", lambda a, k: jwt(time.time() + 900))
    client = FakeClient()
    ident = create_identity(client, "parent", "vault", name="n")
    assert ident.agent_id == "child-1" and ident.policy_ids == ["pol-1"] and ident.seconds_left > 800


def test_create_identity_rolls_back_on_failure(monkeypatch):
    monkeypatch.setattr(identity, "mint_token", lambda a, k: jwt(time.time() + 900))
    client = FakeClient(fail_policy=True)
    with pytest.raises(OneClawError):
        create_identity(client, "parent", "vault")
    assert client.agents.deleted == ["child-1"]  # the child it created was cleaned up


# ── sandbox wiring ──────────────────────────────────────────────────────────────────────────────

def test_helper_is_the_package_file():
    assert HELPER.name == "oneclaw_sandbox.py" and HELPER.is_file()
    assert "Authorization" in HELPER.read_text()  # the boat helper carries the token itself


class FakeBoat:
    def __init__(self):
        self.created = None
        self.stopped = []

    def create(self, create_sandbox_request=None):
        self.created = create_sandbox_request
        return type("C", (), {"sandbox": type("S", (), {"id": "bx_test"})})

    def stop(self, sandbox_id):
        self.stopped.append(sandbox_id)


def _make_oc(monkeypatch):
    s = config.Settings("boat_test", config.BOAT_API_BASE, "1ck_test", None, "parent", "vault")
    monkeypatch.setattr(config.Settings, "oneclaw_client", lambda self: FakeClient())
    oc = OneClaw(s)
    oc.boat = FakeBoat()
    monkeypatch.setattr(identity, "mint_token", lambda a, k: jwt(time.time() + 900))
    import boat_sdk
    monkeypatch.setattr(boat_sdk, "wait_until_ready", lambda *a, **k: None)
    writes = []
    monkeypatch.setattr(boat_sdk, "write_text", lambda api, sid, path, content: writes.append((path, content)))
    monkeypatch.setattr(boat_sdk, "exec_command", lambda *a, **k: None)
    return oc, writes


def test_start_injects_token_and_uploads_helper(monkeypatch):
    oc, writes = _make_oc(monkeypatch)
    sbx = oc.start(ttl_seconds=600, envs={"EXTRA": "1"})
    req = oc.boat.created.model_dump(by_alias=True, exclude_none=True)
    assert req["ttlSeconds"] == 600
    assert req["env"]["ONECLAW_TOKEN"] and req["env"]["ONECLAW_AGENT_ID"] == "child-1"
    assert req["env"]["EXTRA"] == "1" and "/home/user/.oneclaw" in req["env"]["PYTHONPATH"]
    assert any(p.endswith("oneclaw_sandbox.py") for p, _ in writes)  # helper uploaded
    assert sbx.id == "bx_test" and sbx.id in oc._live


def test_stop_revokes_and_stops(monkeypatch):
    oc, _ = _make_oc(monkeypatch)
    sbx = oc.start()
    oc.stop(sbx)
    assert oc.boat.stopped == ["bx_test"]
    assert oc.client.agents.deleted == ["child-1"]  # identity revoked
    assert sbx.id not in oc._live


def test_brand_banner_renders():
    from io import StringIO

    from rich.console import Console

    from boat_oneclaw import brand
    con = Console(file=StringIO(), width=80)
    con.print(brand.banner("test", 80))  # must not raise
    assert "for boat" in str(brand.tagline())


def test_inside_helper_only_stdlib():
    # The in-sandbox helper ships alone into the sandbox: it must not import the host SDKs (boat_sdk / oneclaw).
    src = Path(HELPER).read_text()
    assert "boat_sdk" not in src and "from oneclaw import" not in src
    assert "ONECLAW_TOKEN" in src
