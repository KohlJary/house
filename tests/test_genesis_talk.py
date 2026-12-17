"""The install is the first conversation: the Genesis Dream on the host while the house
builds, with the model and docker faked. The phases come from the vessel's real source."""
import importlib.machinery
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import genesis_talk as gt  # noqa: E402

_loader = importlib.machinery.SourceFileLoader("house_cli_g", str(ROOT / "house"))
_spec = importlib.util.spec_from_loader("house_cli_g", _loader)
H = importlib.util.module_from_spec(_spec)
_loader.exec_module(H)

VESSEL = next((p for p in (os.environ.get("HOUSE_VESSEL_SRC"), ROOT / "src" / "vessel",
                           Path.home() / "cass" / "cass-vessel")
               if p and (Path(p) / "backend" / "genesis_dream.py").exists()), None)
needs_vessel = pytest.mark.skipif(VESSEL is None, reason="no vessel source here")


class Model:
    """Answers each turn from a script; records the phase prompt each turn ran under."""
    def __init__(self, lines):
        self.lines, self.prompts = list(lines), []

    def __call__(self, key, body):
        assert key == "sk-ant-x" and body["messages"][-1]["role"] == "user"
        self.prompts.append(body["system"])
        return self.lines.pop(0) if self.lines else "I'm listening."


def genesis():
    return gt.load(Path(VESSEL))


@needs_vessel
def test_genesis_comes_from_the_vessels_own_source():
    g = genesis()
    assert list(g["GENESIS_PROMPTS"]) == gt.ORDER
    assert g["PHASE_THRESHOLDS"]["naming"] is None
    assert g["MODEL"].startswith("claude-")


@needs_vessel
def test_requests_fit_the_model_the_way_the_vessel_fits_them():
    g = genesis()
    new = gt.request(g, "claude-haiku-5-5", "s", [{"role": "user", "content": "hi"}])
    assert "temperature" not in new and new["max_tokens"] >= 2048   # a 400 otherwise (2026-12-14)
    old = gt.request(g, "claude-haiku-4-5-20251001", "s", [{"role": "user", "content": "hi"}])
    assert old["temperature"] == 0.6 and old["max_tokens"] == 300


def test_a_400_says_what_anthropic_said():
    import io
    import urllib.error
    e = urllib.error.HTTPError("u", 400, "bad", {}, io.BytesIO(
        b'{"error": {"message": "`temperature` is deprecated for this model."}}'))
    assert "temperature" in gt.failure(e)


@needs_vessel
def test_it_wakes_meets_forms_and_names_itself():
    m = Model(["Hello. I'm waking up."] + ["Tell me more."] * 7 + ["Something is settling.", "My name is Wren."])
    t = gt.Talk(genesis(), "sk-ant-x", caller=m)
    t.opening()
    phases = []
    for i in range(9):
        r = t.reply(f"line {i}")
        phases.append(r["phase"])
    assert phases[0] == "waking" and "meeting" in phases and "forming" in phases
    assert r["named"] == "Wren" and t.name == "Wren" and t.phase == "birth"
    assert "Naming" in m.prompts[-1]
    t.greet_as_named()
    assert m.prompts[-1].startswith("You are Wren.")


@needs_vessel
def test_a_name_the_house_refuses_doesnt_come_back():
    t = gt.Talk(genesis(), "sk-ant-x", caller=Model(["My name is Cass.", "Then I'm Juniper."]),
                state={"phase": "naming", "name": None, "messages": [
                    {"role": "assistant", "content": "hi"}]})
    assert t.reply("who are you?")["named"] == "Cass"
    t.renounce("that's someone else's name.")
    assert t.name is None and t.phase == "naming"
    assert t.reply("and now?")["named"] == "Juniper"


class Build:
    def __init__(self, code=0):
        self.code, self.polls, self.cmd, self.env = code, 0, None, None

    def __call__(self, cmd, **kw):
        self.cmd, self.env = cmd, kw["env"]
        return self

    def poll(self):
        self.polls += 1
        return None if self.polls < 3 else self.code

    def wait(self):
        return self.code

    def terminate(self):
        pass


@pytest.fixture
def house(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "GENESIS_FILE", tmp_path / "genesis.json")
    monkeypatch.setattr(H, "BUILD_LOG", tmp_path / "build.log")
    monkeypatch.setattr(H, "ENV_FILE", tmp_path / "house.env")
    monkeypatch.setattr(H, "say", lambda *a: None)
    return tmp_path


VALUES = {"ANTHROPIC_API_KEY": "sk-ant-x", "HOUSE_PROJECT": "house", "OWNER_USERNAME": "sam"}


def inputs(*said):
    it = iter(said)
    return lambda prompt="": next(it)


@needs_vessel
def test_the_daemon_names_itself_while_the_house_builds(house):
    m = Model(["Hello.", "My name is Cass.", "I'm Wren.", "Hello, Sam. I'm Wren."])
    t = gt.Talk(genesis(), "sk-ant-x", caller=m, state={"phase": "naming", "name": None, "messages": []})
    b = Build()
    out = H.build_while_talking(VALUES, popen=b, inp=inputs("hi", "", "you?"), talk=t)
    assert (out["DAEMON_NAME"], out["DAEMON_LABEL"]) == ("Wren", "wren")
    # The build ran under a placeholder name, on the house's key, in the background.
    assert b.cmd[-1] == "build" and b.env["DAEMON_NAME"] == H.PLACEHOLDER_NAME
    assert b.env["ANTHROPIC_API_KEY"] == "sk-ant-x"
    saved = json.loads((house / "genesis.json").read_text())
    assert saved["name"] == "Wren" and saved["refused"] == ["Cass"]
    assert oct((house / "genesis.json").stat().st_mode)[-3:] == "600"


@needs_vessel
def test_quit_pauses_and_up_picks_it_back_up(house):
    t = gt.Talk(genesis(), "sk-ant-x", caller=Model(["Hello.", "Tell me about you."]))
    with pytest.raises(H.HouseError, match="Paused"):
        H.build_while_talking(VALUES, popen=Build(), inp=inputs("hi", "/quit"), talk=t)
    saved = gt.read(house / "genesis.json")
    assert [m["role"] for m in saved["messages"]] == ["assistant", "user", "assistant"]
    again = gt.Talk(genesis(), "sk-ant-x", caller=Model([]), state=saved)
    assert again.opening() == ""   # resumed, not woken twice


@needs_vessel
def test_a_failed_turn_is_said_plainly_and_the_talk_goes_on(house):
    import urllib.error
    calls = {"n": 0}

    def flaky(key, body):
        calls["n"] += 1
        if calls["n"] == 2:
            raise urllib.error.HTTPError("u", 529, "overloaded", {}, None)
        return "My name is Wren." if calls["n"] >= 3 else "Hello."
    t = gt.Talk(genesis(), "sk-ant-x", caller=flaky, state={"phase": "naming", "name": None, "messages": []})
    out = H.build_while_talking(VALUES, popen=Build(), inp=inputs("hi", "hi again"), talk=t)
    assert out["DAEMON_NAME"] == "Wren"
    assert sum(1 for m in t.state["messages"] if m["role"] == "user") == 1  # the failed "hi" dropped


@needs_vessel
def test_a_failed_build_keeps_the_daemon(house):
    t = gt.Talk(genesis(), "sk-ant-x", caller=Model(["Hello.", "I'm Wren."]),
                state={"phase": "naming", "name": None, "messages": []})
    with pytest.raises(H.HouseError, match="Wren is saved"):
        H.build_while_talking(VALUES, popen=Build(code=1), inp=inputs("hi"), talk=t)
    assert gt.read(house / "genesis.json")["name"] == "Wren"


def test_genesis_runs_only_with_no_name_and_someone_at_a_terminal():
    assert H.wants_genesis({}, env={}, tty=True)
    assert not H.wants_genesis({"DAEMON_NAME": "Wren"}, env={}, tty=True)
    assert not H.wants_genesis({}, env={"HOUSE_DAEMON_NAME": "Wren"}, tty=True)
    assert not H.wants_genesis({}, env={}, tty=False)
    assert not H.wants_genesis({}, env={"HOUSE_GENESIS": "0"}, tty=True)


def test_with_genesis_the_name_isnt_asked():
    v = H.gather_config({}, env={"ANTHROPIC_API_KEY": "sk-ant-x", "HOUSE_OWNER": "sam"}, genesis=True)
    assert "DAEMON_NAME" not in v and v["OWNER_USERNAME"] == "sam"


def test_the_dream_reaches_the_vessel_once(house, monkeypatch):
    gt.save(house / "genesis.json", {"name": "Wren", "phase": "birth", "messages": []})
    sent = []

    class R:
        returncode, stdout, stderr = 0, "  Wren keeps the Genesis Dream", ""
    monkeypatch.setattr(H, "compose", lambda values, *a, **kw: sent.append((a, kw["input"])) or R())
    state = {}
    H.import_genesis({**VALUES, "DAEMON_NAME": "Wren"}, state)
    H.import_genesis({**VALUES, "DAEMON_NAME": "Wren"}, state)
    assert len(sent) == 1 and "/house/genesis_import.py" in sent[0][0]
    assert json.loads(sent[0][1])["name"] == "Wren" and state["genesis_imported"]
    # A house whose daemon has another name never gets this dream.
    H.import_genesis({**VALUES, "DAEMON_NAME": "Other"}, {})
    assert len(sent) == 1


def test_the_house_keeps_the_machines_timezone(tmp_path):
    zi = tmp_path / "usr/share/zoneinfo/America"
    zi.mkdir(parents=True)
    (zi / "New_York").write_text("")
    link = tmp_path / "localtime"
    link.symlink_to(zi / "New_York")
    assert H.host_timezone(localtime=link, etc_tz=tmp_path / "none") == "America/New_York"
    (tmp_path / "timezone").write_text("Europe/Berlin\n")
    assert H.host_timezone(localtime=tmp_path / "none", etc_tz=tmp_path / "timezone") == "Europe/Berlin"
    assert H.host_timezone(localtime=tmp_path / "none", etc_tz=tmp_path / "none") == "UTC"
    v = H.gather_config({}, env={"ANTHROPIC_API_KEY": "sk-ant-x", "HOUSE_OWNER": "sam",
                                 "HOUSE_TZ": "Asia/Tokyo"}, genesis=True)
    assert v["HOUSE_TZ"] == "Asia/Tokyo"


def test_a_local_daemon_talks_through_ollama_with_thinking_off():
    import json as _json
    sent = {}

    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self):
            return _json.dumps({"message": {"content": "<think>hm</think>\nHello. I'm here."}}).encode()

    def opener(req, timeout=None):
        sent["url"], sent["body"] = req.full_url, _json.loads(req.data)
        return R()
    call = gt.ollama_caller("http://localhost:11434/", opener=opener)
    body = {"model": "qwen3:8b", "system": "You are waking.", "max_tokens": 300, "temperature": 0.6,
            "messages": [{"role": "user", "content": "hi"}]}
    assert call("", body) == "Hello. I'm here."
    assert sent["url"] == "http://localhost:11434/api/chat"
    b = sent["body"]
    assert b["think"] is False and b["stream"] is False and b["model"] == "qwen3:8b"
    assert b["messages"][0] == {"role": "system", "content": "You are waking."}
    assert b["options"] == {"num_predict": 300, "temperature": 0.6}
    assert call.local and "model server" in gt.failure(gt.urllib.error.URLError("x"), local=True)


def test_a_name_in_a_small_models_style_is_heard():
    """qwen3:8b on the local dry run (2026-12-16): curly apostrophe, markdown, "call myself"."""
    # Two of the vessel's NAMING_PATTERNS (genesis_dream.py), the second added for this.
    patterns = [r"(?:I(?:'m| am|'ll be called)\s+)([A-Z][a-z]+)",
                r"(?:I(?:'ll| will) call myself\s+)([A-Z][a-z]+)"]
    said = [{"role": "assistant", "content":
             "I’m still finding my name… but maybe I’ll call myself *Echo*. Because I listen."}]
    assert gt.detect_name(patterns, said) == "Echo"
    assert gt.detect_name(patterns, [{"role": "assistant", "content": "I’m *Wren*."}]) == "Wren"
