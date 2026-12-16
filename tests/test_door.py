"""The visitor door (door/door.py) and ./house door, with the vessel and docker faked."""
import importlib.machinery
import importlib.util
import io
import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


D = _load("door_srv", ROOT / "door" / "door.py")
H = _load("house_cli_door", ROOT / "house")


# ── per-address limits ─────────────────────────────────────────────────────

def test_limits_count_visits_and_turns_per_address():
    lim = D.Limits(visits=2, turns=3)
    assert lim.take("a", True) is None and lim.take("a", False) is None
    assert lim.take("a", True) is None
    assert "talking" in lim.take("a", False)          # third turn was the last
    assert lim.take("b", True) is None                # someone else isn't affected


def test_limits_stop_new_visits_and_reset_each_day():
    day = ["d1"]
    lim = D.Limits(visits=1, turns=10, today=lambda: day[0])
    assert lim.take("a", True) is None
    assert "visits" in lim.take("a", True)
    day[0] = "d2"
    assert lim.take("a", True) is None


# ── the server, end to end over HTTP with a fake vessel ────────────────────

class FakeVessel:
    def __init__(self):
        self.turns = []

    def __call__(self, req, timeout=None):
        path = req.full_url.split("8000", 1)[1]
        assert req.get_header("Authorization") == "Bearer door-token"
        if path == "/visitor/status":
            body = {"open": True, "daemon_name": "Juniper", "turns_per_visit": 8, "turns_left_today": 5,
                    "max_message_chars": 600, "secret_extra": "x"}
        else:
            sent = json.loads(req.data)
            self.turns.append(sent)
            body = {"ok": True, "reply": "hi, I'm Juniper", "turns_left": 7}
        return io.BytesIO(json.dumps(body).encode())


@pytest.fixture
def door():
    fake = FakeVessel()
    vessel = D.Vessel("http://vessel:8000", "door-token", "https://example.org/get", opener=fake)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), D.make_handler(vessel, D.Limits(1, 2), trust_proxy=False))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def call(path, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(base + path, data=data, headers={"Content-Type": "application/json",
                                                                       **(headers or {})})
        with urllib.request.urlopen(req) as r:
            return r.headers, r.read()
    yield call, fake
    srv.shutdown()


def test_page_and_status_say_only_what_the_page_needs(door):
    call, _ = door
    headers, page = call("/")
    assert b"door.js" in page and b"<script>" not in page
    assert "default-src 'self'" in headers["Content-Security-Policy"]
    s = json.loads(call("/status")[1])
    assert s == {"open": True, "daemon_name": "Juniper", "turns_per_visit": 8, "max_message_chars": 600,
                 "download_url": "https://example.org/get"}


def test_turns_pass_through_and_the_address_cap_holds(door):
    call, fake = door
    r = json.loads(call("/turn", {"message": "hello", "history": []})[1])
    assert r == {"ok": True, "reply": "hi, I'm Juniper", "turns_left": 7}
    assert fake.turns == [{"message": "hello", "history": []}]
    assert json.loads(call("/turn", {"message": "again", "history": [1]})[1])["ok"]
    r = json.loads(call("/turn", {"message": "third", "history": [1]})[1])
    assert r["ok"] is False and "tomorrow" in r["closed"] and len(fake.turns) == 2


def test_x_forwarded_for_is_ignored_unless_trusted(door):
    call, fake = door
    call("/turn", {"message": "a", "history": []}, {"X-Forwarded-For": "1.1.1.1"})
    r = json.loads(call("/turn", {"message": "b", "history": []}, {"X-Forwarded-For": "2.2.2.2"})[1])
    assert r["ok"] is False  # same real address: a second visit is over the cap of 1


def test_a_down_vessel_reads_as_closed():
    def boom(req, timeout=None):
        raise OSError("refused")
    v = D.Vessel("http://vessel:8000", "t", "https://example.org/get", opener=boom)
    assert v.status() == {"open": False, "download_url": "https://example.org/get"}
    assert v.turn("hi", [])["ok"] is False


def test_the_door_wont_start_without_a_token():
    with pytest.raises(SystemExit, match="house door on"):
        D.main(env={})


# ── ./house door ───────────────────────────────────────────────────────────

BASE = {"HOUSE_PROJECT": "house", "VESSEL_PORT": "8000", "DAEMON_NAME": "Juniper", "ANTHROPIC_API_KEY": "k"}


def test_door_values_on_and_off():
    on = H.door_values(BASE, "tok")
    assert on["DOOR_VESSEL_TOKEN"] == "tok" and on["CASS_FEATURE_VISITOR_DOOR"] == "1"
    assert on["COMPOSE_PROFILES"] == "door" and on["ANTHROPIC_API_KEY"] == "k"
    off = H.door_values(on, None)
    assert "DOOR_VESSEL_TOKEN" not in off and "COMPOSE_PROFILES" not in off
    assert off["CASS_FEATURE_VISITOR_DOOR"] == "0" and off["ANTHROPIC_API_KEY"] == "k"


def _use_env(monkeypatch, env_file):
    read, write = H.read_env, H.write_env
    monkeypatch.setattr(H, "read_env", lambda path=env_file: read(path))
    monkeypatch.setattr(H, "write_env", lambda values, path=env_file: write(values, path))
    write(dict(BASE), env_file)


def test_house_door_on_mints_a_token_and_starts_it(monkeypatch, tmp_path):
    env_file = tmp_path / "house.env"
    _use_env(monkeypatch, env_file)
    calls = []

    class R:
        returncode, stdout, stderr = 0, "eyJdoor\n", ""

    def fake_compose(values, *args, **kw):
        calls.append((args, values.get("COMPOSE_PROFILES")))
        return R()
    monkeypatch.setattr(H, "compose", fake_compose)
    monkeypatch.setattr(H, "wait_healthy", lambda *a, **k: None)
    monkeypatch.setattr(H, "say", lambda *a: None)
    H.main(["door", "on"])
    assert calls[0][0][:4] == ("exec", "-T", "vessel", "python") and "scripts/door_token.py" in calls[0][0]
    assert calls[1] == (("up", "-d"), "door")
    saved = H.read_env(env_file)
    assert saved["DOOR_VESSEL_TOKEN"] == "eyJdoor" and saved["CASS_FEATURE_VISITOR_DOOR"] == "1"

    calls.clear()
    H.main(["door", "off"])
    assert calls[0][0] == ("--profile", "door", "rm", "-sf", "door") and calls[1] == (("up", "-d"), None)
    saved = H.read_env(env_file)
    assert "DOOR_VESSEL_TOKEN" not in saved and saved["CASS_FEATURE_VISITOR_DOOR"] == "0"


def test_house_door_on_without_a_vessel_says_so(monkeypatch, tmp_path):
    env_file = tmp_path / "house.env"
    _use_env(monkeypatch, env_file)

    class R:
        returncode, stdout, stderr = 1, "", "no such service"
    monkeypatch.setattr(H, "compose", lambda *a, **k: R())
    with pytest.raises(SystemExit, match="door token"):
        H.main(["door", "on"])
    assert "DOOR_VESSEL_TOKEN" not in H.read_env(env_file)
