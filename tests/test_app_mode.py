"""HOUSE_UI=app: the desktop window drives ./house over JSON lines (desktop/). The model
and docker are faked; nothing here starts a house."""
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import genesis_talk as gt  # noqa: E402
from test_genesis_talk import VALUES, Build, Model, genesis, needs_vessel  # noqa: E402

_loader = importlib.machinery.SourceFileLoader("house_cli_app", str(ROOT / "house"))
_spec = importlib.util.spec_from_loader("house_cli_app", _loader)
H = importlib.util.module_from_spec(_spec)
_loader.exec_module(H)


@pytest.fixture
def app(monkeypatch, capsys):
    monkeypatch.setenv("HOUSE_UI", "app")

    def answers(*lines):
        monkeypatch.setattr(sys, "stdin", io.StringIO("".join(f"{x}\n" for x in lines)))

    def events():
        return [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.strip()]
    answers()
    return answers, events


def test_say_and_ask_are_one_json_line_each(app):
    answers, events = app
    answers("sam", "")
    H.say("Fetching babelr")
    assert H.ask("Your username in the house", "kohl") == "sam"
    assert H.ask("Your username in the house", "kohl") == "kohl"   # empty: the default
    got = events()
    assert got[0] == {"say": "Fetching babelr"}
    assert got[1] == {"ask": "Your username in the house", "default": "kohl", "secret": False, "talk": False}


def test_a_closed_window_is_a_plain_stop_not_a_hang(app):
    answers, _ = app
    answers()
    with pytest.raises(H.HouseError, match="the window closed"):
        H.ask("Your Anthropic API key", secret=True)


def test_the_key_is_asked_as_a_secret_and_never_echoed(app):
    answers, events = app
    answers("sk-ant-test", "sam")
    v = H.gather_config({}, env={}, genesis=True)
    assert v["ANTHROPIC_API_KEY"] == "sk-ant-test" and v["OWNER_USERNAME"] == "sam"
    got = events()
    assert got[0]["secret"] is True and "sk-ant-test" not in json.dumps(got)


def test_the_window_counts_as_someone_to_talk_to(monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))   # not a terminal
    assert not H.wants_genesis({}, env={})
    monkeypatch.setenv("HOUSE_UI", "app")
    assert H.wants_genesis({}, env={})


@needs_vessel
def test_the_genesis_talk_comes_through_as_events(app, tmp_path, monkeypatch):
    answers, events = app
    monkeypatch.setattr(H, "GENESIS_FILE", tmp_path / "genesis.json")
    monkeypatch.setattr(H, "BUILD_LOG", tmp_path / "build.log")
    monkeypatch.setattr(H, "ENV_FILE", tmp_path / "house.env")
    answers("hi", "", "who are you?")
    t = gt.Talk(genesis(), "sk-ant-x", caller=Model(["Hello.", "Tell me more.", "I'm Wren.", "Hello, Sam."]),
                state={"phase": "naming", "name": None, "messages": []})
    out = H.build_while_talking(VALUES, popen=Build(), talk=t)
    assert out["DAEMON_NAME"] == "Wren"
    got = events()
    said = [e["them"] for e in got if "them" in e]
    assert said == ["Hello.", "Tell me more.", "I'm Wren.", "Hello, Sam."]
    turns = [e for e in got if e.get("talk")]
    assert len(turns) == 3 and turns[0]["ask"] == "you"
    status = [e["status"] for e in got if "status" in e]
    assert status and status[0].startswith("naming") and "the house:" in status[0]
    assert not any("them: " in e.get("say", "") for e in got)   # nothing doubled as plain text


def test_the_welcome_carries_what_the_window_needs_to_log_in(app):
    _, events = app
    H.print_welcome({"BABELR_PORT": "3300", "OWNER_EMAIL": "sam@house.local", "OWNER_PASSWORD": "pw",
                     "DAEMON_NAME": "Wren", "DAEMON_LABEL": "wren", "HOUSE_SERVER": "House",
                     "HOUSE_PROJECT": "house"})
    done = [e["done"] for e in events() if "done" in e]
    assert done == [{"url": "http://localhost:3300", "email": "sam@house.local", "password": "pw",
                     "daemon": "Wren", "label": "wren", "project": "house"}]


def test_terminal_output_is_unchanged_without_the_app(monkeypatch, capsys):
    monkeypatch.delenv("HOUSE_UI", raising=False)
    H.say("plain")
    H.them("Hello.")
    assert capsys.readouterr().out == "plain\nthem: Hello.\n\n"


def test_a_stop_reaches_the_window_as_an_error_event(tmp_path):
    shutil.copy(ROOT / "house", tmp_path / "house")
    r = subprocess.run([sys.executable, str(tmp_path / "house"), "status"], capture_output=True, text=True,
                       env={**os.environ, "HOUSE_UI": "app"}, timeout=30)
    assert r.returncode != 0
    assert json.loads(r.stdout.strip().splitlines()[-1]) == {"error": "No house here yet. Run ./house up."}


def test_a_first_run_in_the_window_takes_free_ports(monkeypatch):
    monkeypatch.setenv("HOUSE_UI", "app")
    busy = {3000, 3001, 8000}
    v = H.gather_config({}, env={"HOUSE_UI": "app", "ANTHROPIC_API_KEY": "sk-ant-x", "HOUSE_OWNER": "sam"},
                        genesis=True, taken=lambda p: p in busy)
    assert (v["BABELR_PORT"], v["VESSEL_PORT"]) == ("3002", "8001")
    # A house that already has its ports keeps them; the terminal keeps the old defaults.
    kept = H.gather_config({**v, "BABELR_PORT": "3000"}, env={"HOUSE_UI": "app"}, genesis=True,
                          taken=lambda p: True)
    assert kept["BABELR_PORT"] == "3000"
    plain = H.gather_config({}, env={"ANTHROPIC_API_KEY": "sk-ant-x", "HOUSE_OWNER": "sam"}, genesis=True,
                            taken=lambda p: True)
    assert plain["BABELR_PORT"] == "3000"


def test_a_refused_key_is_forgotten_so_trying_again_asks(app, tmp_path, monkeypatch):
    env = tmp_path / "house.env"
    H.write_env({"ANTHROPIC_API_KEY": "sk-ant-bad", "DAEMON_NAME": "Wren", "DAEMON_LABEL": "wren",
                 "OWNER_USERNAME": "sam", "BABELR_PORT": "3000", "VESSEL_PORT": "8000"}, env)
    real_write = H.write_env
    monkeypatch.setattr(H, "ENV_FILE", env)
    real_read = H.read_env
    monkeypatch.setattr(H, "read_env", lambda path=None: real_read(env))
    monkeypatch.setattr(H, "write_env", lambda values, path=None: real_write(values, env))
    monkeypatch.setattr(H, "machine_problems", lambda: [])
    monkeypatch.setattr(H, "port_problems", lambda values: [])
    monkeypatch.setattr(H, "check_api_key", lambda key: "refused")
    with pytest.raises(H.HouseError, match="try again and paste the right one"):
        H.cmd_up(None)
    assert "ANTHROPIC_API_KEY" not in env.read_text()
    assert "DAEMON_NAME=Wren" in env.read_text()
