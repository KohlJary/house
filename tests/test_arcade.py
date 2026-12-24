# SPDX-License-Identifier: MIT
"""house-arcade: one door to the house's games, against fakes (no DF, no docker needed)."""
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "arcade"))
import arcade as A  # noqa: E402

FAKES = Path(__file__).resolve().parent / "arcade_fakes"
FAKE_GAME = FAKES / "fake_game.py"
FAKE_DF = FAKES / "fake_dfhack_run.py"
LUA = ("screen", "situation", "path", "key", "click", "click_text")


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def house(tmp_path, monkeypatch):
    tokens = tmp_path / "tokens"
    tokens.mkdir()
    (tokens / "cass").write_text("tok-cass\n")
    (tokens / "eris").write_text("tok-eris\n")
    (tokens / "NotADaemon").write_text("tok-bad\n")
    lua = tmp_path / "lua"
    lua.mkdir()
    for s in LUA + ("evil",):   # evil.lua: a script that's there but not the connector's
        (lua / f"{s}.lua").write_text("-- fake\n")
    log = tmp_path / "df.log"
    monkeypatch.setenv("FAKE_DF_LOG", str(log))
    clock = Clock()
    df = A.DwarfFortress([sys.executable, str(FAKE_DF)], lua, lease_seconds=600, clock=clock)
    save = tmp_path / "saved.txt"
    fake = A.Manifest("fake", lambda d, p: [sys.executable, str(FAKE_GAME), p], env={"SAVE_FILE": str(save)})
    term = A.Terminal({"fake": fake}, idle_seconds=900, clock=clock, settle=1.5)
    arc = A.Arcade(A.Tokens(tokens), df, term)
    servers = A.serve(arc, ["127.0.0.1"], 0)
    port = servers[0].server_address[1]

    def call(method, path, body=None, token="tok-cass"):
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {token}"} if token else {})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    yield type("H", (), {"call": staticmethod(call), "log": log, "clock": clock, "save": save,
                         "term": term, "df": df, "tmp": tmp_path})
    term.close_all()
    for s in servers:
        s.shutdown()


def df_calls(log):
    return [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []


# -- the door -------------------------------------------------------------------------------

def test_no_token_no_entry(house):
    assert house.call("GET", "/games", token=None)[0] == 401
    assert house.call("GET", "/games", token="tok-nobody")[0] == 401
    assert house.call("GET", "/games", token="tok-bad")[0] == 401   # file name isn't a daemon name
    code, out = house.call("GET", "/games", token="tok-eris")
    assert code == 200 and out["daemon"] == "eris"


@pytest.mark.parametrize("addr", ["0.0.0.0", "::", "8.8.8.8"])
def test_never_every_interface_or_a_public_one(addr):
    with pytest.raises(ValueError):
        A.check_bind(addr)


def test_loopback_and_the_docker_bridge_are_fine():
    assert A.check_bind("127.0.0.1") == "127.0.0.1"
    assert A.check_bind("172.17.0.1") == "172.17.0.1"


# -- Dwarf Fortress -------------------------------------------------------------------------

def test_df_scripts_pass_through_as_the_connector_runs_them(house):
    code, out = house.call("POST", "/df/run", {"script": "screen"})
    assert code == 200 and out["returncode"] == 0 and "FOCUS dungeonmode" in out["stdout"]
    code, out = house.call("POST", "/df/run", {"script": "key", "args": ["A_MOVE_N", "SELECT"]})
    assert code == 200 and out["stdout"].strip() == "A_MOVE_N SELECT"
    code, out = house.call("POST", "/df/run", {"script": "click", "args": [3, "4"]})
    assert out["stdout"].strip() == "3 4"
    calls = df_calls(house.log)
    assert [Path(c[2]).stem for c in calls] == ["screen", "key", "click"]
    assert all(c[:2] == ["lua", "-f"] for c in calls)


@pytest.mark.parametrize("body", [
    {"script": "lua", "args": ["print(1)"]},              # no arbitrary lua
    {"script": "evil", "args": [1, 2]},                   # in the lua dir, not in the six
    {"script": "unit_record", "args": ["1"]},             # promotion's scripts aren't a player's
    {"script": "../screen"},
    {"script": "screen", "args": ["extra"]},
    {"script": "key", "args": ["rm -rf"]},
    {"script": "key", "args": ["A_MOVE_N"] * 31},
    {"script": "key", "args": []},
    {"script": "click", "args": [400, 1]},
    {"script": "click", "args": ["x", 1]},
    {"script": "click_text", "args": ["x" * 81]},
    {"script": "path", "args": ["a\x1bb"]},
])
def test_df_refuses_anything_a_player_couldnt_do(house, body):
    code, out = house.call("POST", "/df/run", body)
    assert code == 400, out
    assert df_calls(house.log) == []


def test_one_daemon_in_df_at_a_time_with_a_lease(house):
    assert house.call("POST", "/df/run", {"script": "screen"})[0] == 200
    code, out = house.call("POST", "/df/run", {"script": "screen"}, token="tok-eris")
    assert code == 409 and "someone else" in out["error"]
    assert house.call("GET", "/df/status", token="tok-eris")[1] == {"up": True, "free": False, "yours": False}
    house.clock.t += 599
    assert house.call("POST", "/df/run", {"script": "screen"}, token="tok-eris")[0] == 409
    house.clock.t += 2   # 601s since cass's last call: the lease lapsed
    assert house.call("POST", "/df/run", {"script": "screen"}, token="tok-eris")[0] == 200
    assert house.call("POST", "/df/release", {})[1] == {"released": False}
    assert house.call("POST", "/df/release", {}, token="tok-eris")[1] == {"released": True}
    assert house.call("POST", "/df/run", {"script": "screen"})[0] == 200


def test_df_down_is_reported_not_hidden(house, monkeypatch):
    monkeypatch.setenv("FAKE_DF_DOWN", "1")
    code, out = house.call("POST", "/df/run", {"script": "situation"})
    assert code == 200 and out["returncode"] == 1 and "not running" in out["stderr"]
    assert house.call("GET", "/df/status")[1]["up"] is False


def test_no_dfhack_run_is_a_502(tmp_path):
    df = A.DwarfFortress(None, tmp_path)
    with pytest.raises(A.GameDown):
        df.run("cass", "screen", [])
    assert df.status("cass") == {"up": False, "free": True, "yours": False}


# -- terminal games -------------------------------------------------------------------------

def test_a_term_session_start_screen_send_end(house):
    code, out = house.call("POST", "/term/start", {"game": "fake"})
    assert code == 200, out
    sid = out["session"]
    assert out["lines"][0].startswith("Cass welcome") and out["cursor"] == [5, 2]
    code, out = house.call("POST", f"/term/{sid}/send", {"keys": "ll"})
    assert out["cursor"] == [7, 2]
    code, out = house.call("POST", f"/term/{sid}/send", {"keys": ["h", "Esc"]})
    assert out["cursor"] == [6, 2] and "esc" in out["lines"][0]
    assert house.call("GET", f"/term/{sid}/screen")[1]["lines"][2][6] == "@"
    code, out = house.call("POST", f"/term/{sid}/end", {})
    assert out["ended"] and out["was_running"]
    assert house.save.read_text() == "saved Cass at 6\n"   # SIGHUP: the game saved
    assert house.call("GET", f"/term/{sid}/screen")[0] == 404


@pytest.mark.parametrize("keys", ["l" * 31, ["Enter2"], ["\x03"], [], "", ["ll"]])
def test_keys_are_capped_and_named(house, keys):
    sid = house.call("POST", "/term/start", {"game": "fake"})[1]["session"]
    assert house.call("POST", f"/term/{sid}/send", {"keys": keys})[0] == 400


def test_one_session_per_game_and_only_its_daemon_drives_it(house):
    sid = house.call("POST", "/term/start", {"game": "fake"})[1]["session"]
    code, out = house.call("POST", "/term/start", {"game": "fake"}, token="tok-eris")
    assert code == 409
    assert house.call("GET", f"/term/{sid}/screen", token="tok-eris")[0] == 403
    assert house.call("POST", f"/term/{sid}/send", {"keys": "q"}, token="tok-eris")[0] == 403
    assert house.call("POST", f"/term/{sid}/end", {}, token="tok-eris")[0] == 403
    games = house.call("GET", "/games", token="tok-eris")[1]["term"]
    assert games["fake"] == {"available": True, "busy": True, "yours": None}
    again = house.call("POST", "/term/start", {"game": "fake"})[1]
    assert again["session"] == sid and again["resumed"] is True


def test_the_save_name_is_the_daemons_own(house):
    assert house.call("POST", "/term/start", {"game": "fake", "player": "Cass"})[0] == 200
    code, out = house.call("POST", "/term/start", {"game": "fake", "player": "Cass"}, token="tok-eris")
    assert code == 403   # refused before it's even busy: never another daemon's save
    code, out = house.call("POST", "/term/start", {"game": "fake", "player": "Eris"}, token="tok-eris")
    assert code == 409
    assert house.call("POST", "/term/start", {"game": "nope"})[0] == 404


def test_an_idle_session_is_ended_and_saved(house):
    sid = house.call("POST", "/term/start", {"game": "fake"}, token="tok-eris")[1]["session"]
    house.clock.t += 899
    assert house.term.reap() == []
    house.clock.t += 1
    assert house.term.reap() == [sid]
    assert house.save.read_text().startswith("saved Eris")
    assert house.call("POST", "/term/start", {"game": "fake"})[0] == 200   # free again


def test_a_game_that_exits_says_so(house):
    sid = house.call("POST", "/term/start", {"game": "fake"})[1]["session"]
    out = house.call("POST", f"/term/{sid}/send", {"keys": "q"})[1]
    assert out["alive"] is False and "bye" in out["lines"][0]
    assert house.call("POST", f"/term/{sid}/end", {})[1]["was_running"] is False


# -- the real games' launch lines -----------------------------------------------------------

def test_launch_lines_keep_saves_per_daemon_and_boxes_closed(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "NETHACK_SYSTEM", tmp_path / "none")
    m = A.default_manifests(tmp_path / "games", image="img", nethack="/bin/nethack")
    nh = m["nethack"].argv("cass", "Cass")
    assert nh == ["/bin/nethack", "-d", str(tmp_path / "games" / "nethack"), "-u", "Cass"]
    assert (tmp_path / "games" / "nethack" / "save").is_dir()   # one playground: shared bones
    crawl = m["crawl"].argv("eris", "Eris")
    assert crawl[:3] == ["docker", "run", "--rm"]
    assert f"{tmp_path / 'games' / 'crawl' / 'eris'}:/home/player/.crawl" in crawl
    assert crawl[-3:] == ["crawl", "-name", "Eris"]
    for flag in ("--network", "--cap-drop", "no-new-privileges"):
        assert flag in crawl
    assert crawl[crawl.index("--network") + 1] == "none"
    ang = m["angband"].argv("cass", "Cass")
    assert f"{tmp_path / 'games' / 'angband' / 'cass'}:/home/player/angband" in ang
    assert "-uCass" in ang and "-dsave=/home/player/angband/save" in ang
    assert all((tmp_path / "games" / "angband" / "cass" / d).is_dir() for d in ("save", "user", "apex"))
    assert A.container_name("crawl", "eris") in crawl
    cdda = m["cataclysm"].argv("eris", "Eris")
    base = tmp_path / "games" / "cataclysm" / "eris"
    assert f"{base / 'share'}:/home/player/.local/share" in cdda
    assert f"{base / 'config'}:/home/player/.config" in cdda
    assert cdda[-1] == "cataclysm" and "none" in cdda
    assert list(m) == ["nethack", "crawl", "cataclysm", "angband"]


@pytest.mark.skipif(not (os.environ.get("ARCADE_REAL_NETHACK") and os.access(A.NETHACK, os.X_OK)),
                    reason="opt-in: ARCADE_REAL_NETHACK=1 and the host's NetHack")
def test_real_nethack_starts_in_a_scratch_playground(tmp_path):
    term = A.Terminal(A.default_manifests(tmp_path / "games"), settle=4.0)
    try:
        out = term.start("cass", "nethack")
        text = "\n".join(out["lines"])
        assert out["alive"] and ("NetHack" in text or "Shall I pick" in text or "Cass" in text), text
        assert (tmp_path / "games" / "nethack" / "nhdat").exists()
    finally:
        term.close_all()


# -- the map hook: DF's onMapLoad/onMapUnload write house-state.txt; reading it calls nothing in DF

def test_map_state_reads_the_hook_file_and_calls_nothing_in_df(house):
    run = house.tmp / "game" / "dfhack-run"
    run.parent.mkdir()
    run.write_text("")
    house.df.command = [sys.executable, str(run)]
    assert house.call("GET", "/df/map")[1] == {"known": False, "map": False, "at": 0}
    (run.parent / "house-state.txt").write_text("map 1798141480\n")
    assert house.call("GET", "/df/map")[1] == {"known": True, "map": True, "at": 1798141480}
    (run.parent / "house-state.txt").write_text("none 1798141999\n")
    assert house.call("GET", "/df/map")[1]["map"] is False
    assert house.call("GET", "/df/map", token=None)[0] == 401
    assert df_calls(house.log) == []
