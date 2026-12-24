# SPDX-License-Identifier: MIT
"""house-arcade recordings: per-session folders, the feed in, the read API, against fakes
(a fake ffmpeg; no X server). One opt-in test records a scratch Xvfb with the real ffmpeg."""
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "arcade"))
import arcade as A  # noqa: E402
import recordings as R  # noqa: E402

FAKES = Path(__file__).resolve().parent / "arcade_fakes"
FAKE_GAME = FAKES / "fake_game.py"
FAKE_DF = FAKES / "fake_dfhack_run.py"
FAKE_FFMPEG = FAKES / "fake_ffmpeg.py"
LUA = ("screen", "situation", "path", "key", "click", "click_text")
RECORDER = [sys.executable, str(FAKE_FFMPEG), "-i", ":78", "{out}"]
GRAB = [sys.executable, str(FAKE_FFMPEG), "-i", ":78", "-"]


class Clock:
    def __init__(self, t=1000.0, step=0.0):
        self.t, self.step = t, step

    def __call__(self):
        self.t += self.step
        return self.t


def make_house(tmp_path, monkeypatch, recorder=RECORDER, grab=GRAB):
    tokens = tmp_path / "tokens"
    tokens.mkdir()
    (tokens / "cass").write_text("tok-cass\n")
    (tokens / "eris").write_text("tok-eris\n")
    readers = tmp_path / "readers"
    readers.mkdir()
    (readers / "babelr").write_text("tok-reader\n")
    os.chmod(readers / "babelr", 0o600)
    lua = tmp_path / "lua"
    lua.mkdir()
    for s in LUA:
        (lua / f"{s}.lua").write_text("-- fake\n")
    monkeypatch.setenv("FAKE_DF_LOG", str(tmp_path / "df.log"))
    monkeypatch.setenv("FAKE_GRAB_LOG", str(tmp_path / "grab.log"))
    clock = Clock()
    wall = Clock(1798000000.0, step=1.0)   # every reading a second on: started times sort
    recs = R.Recordings(tmp_path / "recordings", recorder=recorder, grab=grab, clock=clock, wall=wall,
                        stop_grace=5.0)
    df = A.DwarfFortress([sys.executable, str(FAKE_DF)], lua, lease_seconds=600, clock=clock, recordings=recs)
    fake = A.Manifest("fake", lambda d, p: [sys.executable, str(FAKE_GAME), p],
                      env={"SAVE_FILE": str(tmp_path / "saved.txt")})
    term = A.Terminal({"fake": fake}, idle_seconds=900, clock=clock, settle=1.5, recordings=recs)
    arc = A.Arcade(A.Tokens(tokens), df, term, readers=A.Readers(readers), recordings=recs)
    servers = A.serve(arc, ["127.0.0.1"], 0)
    port = servers[0].server_address[1]

    def raw(method, path, body=None, token="tok-cass", headers=None):
        h = {"Authorization": f"Bearer {token}"} if token else {}
        h.update(headers or {})
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method,
                                     data=json.dumps(body).encode() if body is not None else None, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def call(method, path, body=None, token="tok-cass"):
        code, _, data = raw(method, path, body, token)
        return code, json.loads(data) if data else None

    def read(path, token="tok-reader"):
        return call("GET", path, token=token)

    h = type("H", (), {"call": staticmethod(call), "raw": staticmethod(raw), "read": staticmethod(read),
                       "clock": clock, "recs": recs, "df": df, "term": term, "tmp": tmp_path,
                       "dir": tmp_path / "recordings", "readers": readers, "tokens": tokens})
    return h, servers


@pytest.fixture
def house(tmp_path, monkeypatch):
    h, servers = make_house(tmp_path, monkeypatch)
    yield h
    h.term.close_all()
    h.df.close()
    for s in servers:
        s.shutdown()


def meta(h, rid):
    return json.loads((h.dir / rid / "meta.json").read_text())


def lines(path):
    return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []


def recording(h):
    """Wait until the fake recorder is up (its SIGINT handler in place), as ffmpeg would be."""
    rid = h.df.rec.id
    for _ in range(100):
        if (h.dir / rid / "video.mp4").exists():
            return rid
        time.sleep(0.05)
    raise AssertionError("the fake recorder never started")


def only_session(h):
    out = h.read("/live")[1]["sessions"]
    assert len(out) == 1, out
    return out[0]["id"]


# -- Dwarf Fortress: a lease is a recording -------------------------------------------------

def test_a_df_lease_records_video_until_released(house):
    assert house.read("/live")[1] == {"sessions": []}
    assert house.call("POST", "/df/run", {"script": "screen"})[0] == 200
    rid = only_session(house)
    assert recording(house) == rid
    m = meta(house, rid)
    assert m["game"] == "dwarf_fortress" and m["daemon"] == "cass" and m["video"] is True
    assert m["ended"] is None and m["sharing"] == "no" and m["share_ok"] is None
    proc = house.recs._proc
    assert proc is not None and proc.poll() is None
    assert house.call("POST", "/df/run", {"script": "screen"})[0] == 200   # same lease, same recording
    assert only_session(house) == rid
    assert house.call("POST", "/df/release", {})[1] == {"released": True}
    assert proc.poll() == 0                      # stopped by SIGINT, exited cleanly
    m = meta(house, rid)
    assert m["ended"] and m["how_it_ended"] == "released" and m["video"] is True
    assert (house.dir / rid / "video.mp4").read_text() == "recording\nfinished\n"   # finalised
    assert m["bytes"] >= len("recording\nfinished\n")
    assert house.read("/live")[1] == {"sessions": []}


def test_a_lapsed_lease_stops_its_recording_and_the_next_lease_is_a_new_one(house):
    house.call("POST", "/df/run", {"script": "screen"})
    first = recording(house)
    p1 = house.recs._proc
    house.clock.t += 601
    house.df.reap()
    assert p1.poll() == 0
    assert meta(house, first)["how_it_ended"] == "lease expired"
    assert house.call("POST", "/df/run", {"script": "screen"}, token="tok-eris")[0] == 200
    second = only_session(house)
    assert second != first and meta(house, second)["daemon"] == "eris"
    assert house.recs._proc is not p1 and house.recs._proc.poll() is None   # one recorder, the new one


def test_one_recorder_at_a_time(house):
    house.call("POST", "/df/run", {"script": "screen"})
    recording(house)
    old_rec, old_proc = house.df.rec, house.recs._proc
    new = house.recs.start("dwarf_fortress", "cass", video=True)   # a second start stops the first
    assert old_proc.poll() == 0 and house.recs._proc.poll() is None
    house.recs.end(new, "test")
    house.recs.end(old_rec, "test")
    # the first's video stopped when the second started; its meta still closes
    assert meta(house, old_rec.id)["ended"]


@pytest.mark.parametrize("recorder,env", [
    (["/nonexistent/ffmpeg", "{out}"], {}),           # no ffmpeg at all
    (RECORDER, {"FAKE_FFMPEG_FAIL": "1"}),             # ffmpeg that fails at once
])
def test_no_or_failing_ffmpeg_never_breaks_play(tmp_path, monkeypatch, recorder, env):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    h, servers = make_house(tmp_path, monkeypatch, recorder=recorder)
    try:
        code, out = h.call("POST", "/df/run", {"script": "key", "args": ["A_MOVE_N"]})
        assert code == 200 and out["stdout"].strip() == "A_MOVE_N"
        rid = only_session(h)
        assert h.call("POST", "/feed", {"kind": "look", "seen": "x"})[0] == 200
        time.sleep(0.3)
        assert h.call("POST", "/df/release", {})[1] == {"released": True}
        m = meta(h, rid)
        assert m["video"] is False and m["how_it_ended"] == "released"
        assert not (h.dir / rid / "video.mp4").exists()
        assert h.raw("GET", f"/rec/{rid}/video.mp4", token="tok-reader")[0] == 404
    finally:
        h.term.close_all()
        h.df.close()
        for s in servers:
            s.shutdown()


def test_a_recorder_that_wont_stop_is_ended_and_says_no_video(house, monkeypatch):
    monkeypatch.setenv("FAKE_FFMPEG_DEAF", "1")
    house.recs.stop_grace = 0.5
    house.call("POST", "/df/run", {"script": "screen"})
    rid = recording(house)
    proc = house.recs._proc
    assert house.call("POST", "/df/release", {})[1] == {"released": True}
    assert proc.poll() is not None
    m = meta(house, rid)
    assert m["video"] is False and m["how_it_ended"] == "released"


# -- the feed in -----------------------------------------------------------------------------

def test_feed_needs_an_open_session(house):
    assert house.call("POST", "/feed", {"kind": "look", "seen": "x"})[0] == 409
    assert house.call("POST", "/feed", {"kind": "look"}, token=None)[0] == 401
    assert house.call("POST", "/feed", {"kind": "look"}, token="tok-reader")[0] == 401
    house.call("POST", "/df/run", {"script": "screen"})
    assert house.call("POST", "/feed", {"kind": "look"}, token="tok-eris")[0] == 409   # not eris's
    assert house.call("POST", "/feed", {"kind": "bogus"})[0] == 400


def test_feed_events_are_written_as_sent_with_t_and_meta_follows(house):
    house.call("POST", "/df/run", {"script": "screen"})
    rid = only_session(house)
    house.clock.t += 1.5
    code, out = house.call("POST", "/feed", {"at": "2026-12-24T10:00:00", "kind": "look", "seen": "a fort",
                                             "game": "dwarf_fortress", "sharing": "ask"})
    assert code == 200 and out == {"session": rid, "t": 1.5}
    house.call("POST", "/feed", {"kind": "note", "at": "x", "private": True, "sharing": "ask"})
    house.call("POST", "/feed", {"kind": "note", "at": "y", "private": False, "text": "dig here",
                                 "pending_yes": True, "sharing": "ask"})
    assert meta(house, rid)["share_ok"] is None
    house.clock.t += 2
    house.call("POST", "/feed", {"kind": "end", "summary": "dug", "share_ok": True, "sharing": "ask"})
    ev = lines(house.dir / rid / "feed.jsonl")
    assert ev[0] == {"t": 1.5, "at": "2026-12-24T10:00:00", "kind": "look", "seen": "a fort"}
    assert ev[1] == {"t": 1.5, "at": "x", "kind": "note", "private": True}   # no text, ever
    assert ev[2]["text"] == "dig here" and ev[2]["pending_yes"] is True
    assert ev[3] == {"t": 3.5, "at": ev[3]["at"], "kind": "end", "summary": "dug", "share_ok": True}
    m = meta(house, rid)
    assert m["sharing"] == "ask" and m["share_ok"] is True
    assert house.read(f"/rec/{rid}/feed")[1] == {"events": ev}
    assert house.read(f"/live/{rid}/feed?since=2")[1] == {"events": ev[2:], "next": 4}
    assert house.read(f"/live/{rid}/feed?since=9")[1] == {"events": [], "next": 4}


def test_feed_picks_the_session_by_game_when_both_are_open(house):
    house.call("POST", "/df/run", {"script": "screen"})
    df_id = house.df.rec.id
    sid = house.call("POST", "/term/start", {"game": "fake"})[1]["session"]
    assert house.call("POST", "/feed", {"kind": "look", "game": "dwarf_fortress"})[1]["session"] == df_id
    assert house.call("POST", "/feed", {"kind": "look", "game": "term_game"})[1]["session"] == sid
    assert house.call("POST", "/feed", {"kind": "look", "game": "fake"})[1]["session"] == sid
    assert house.call("POST", "/feed", {"kind": "look", "game": "nethack"})[0] == 409


# -- terminal games: frames ------------------------------------------------------------------

def test_a_term_session_records_its_screens(house):
    sid = house.call("POST", "/term/start", {"game": "fake"})[1]["session"]
    assert only_session(house) == sid
    m = meta(house, sid)
    assert m["game"] == "fake" and m["frames"] is True and m["video"] is False
    house.call("POST", f"/term/{sid}/send", {"keys": "ll"})
    house.call("GET", f"/term/{sid}/screen")          # unchanged: no new frame
    live = house.read(f"/live/{sid}/screen")[1]
    assert live["screen"].splitlines()[2][7] == "@"
    assert house.raw("GET", f"/live/{sid}/screen.jpg", token="tok-reader")[0] == 404
    house.call("POST", f"/term/{sid}/end", {})
    frames = lines(house.dir / sid / "frames.jsonl")
    assert frames[0]["screen"].startswith("Cass welcome")
    assert frames[-1]["screen"].splitlines()[2][7] == "@"
    assert all(a["screen"] != b["screen"] for a, b in zip(frames, frames[1:]))   # only changes
    assert set(frames[0]) == {"t", "screen"}
    m = meta(house, sid)
    assert m["how_it_ended"] == "ended" and m["bytes"] > 0
    assert house.read(f"/rec/{sid}/frames")[1] == {"frames": frames}
    assert house.read(f"/live/{sid}/screen")[0] == 404   # not live any more


def test_frames_are_kept_at_most_four_a_second_but_the_last_always(tmp_path):
    clock = Clock()
    rec = R.Recording(tmp_path, "s1", "fake", "cass", video=False, frames=True, clock=clock, wall=time.time)
    assert rec.frame("a")
    clock.t += 0.1
    assert not rec.frame("b")            # too soon
    assert rec.frame("c", force=True)    # the last screen of a call
    assert not rec.frame("c", force=True)
    clock.t += 0.3
    assert rec.frame("d")
    assert [f["screen"] for f in lines(tmp_path / "s1" / "frames.jsonl")] == ["a", "c", "d"]


def test_an_idle_term_session_says_so(house):
    sid = house.call("POST", "/term/start", {"game": "fake"}, token="tok-eris")[1]["session"]
    house.clock.t += 900
    house.term.reap()
    assert meta(house, sid)["how_it_ended"] == "idle"


def test_sessions_left_open_by_a_crash_are_closed_at_start(tmp_path):
    base = tmp_path / "recs"
    old = R.Recordings(base, recorder=None, grab=None)
    cut = old.start("fake", "cass", rid="cut1", frames=True)
    cut.frame("a screen")
    done = old.start("fake", "cass", rid="done1", frames=True)
    old.end(done, "ended")
    new = R.Recordings(base, recorder=None, grab=None)
    live = new.start("fake", "eris", rid="live1", frames=True)
    assert new.close_stale() == ["cut1"]
    m = json.loads((base / "cut1" / "meta.json").read_text())
    assert m["ended"] and m["how_it_ended"].startswith("cut off") and m["bytes"] > 0
    assert json.loads((base / "done1" / "meta.json").read_text())["how_it_ended"] == "ended"
    assert json.loads((base / "live1" / "meta.json").read_text())["ended"] is None
    assert live.open


# -- the read API ----------------------------------------------------------------------------

def test_reader_and_daemon_tokens_are_kept_apart(house):
    house.call("POST", "/df/run", {"script": "screen"})
    for path in ("/rec/sessions", "/live"):
        assert house.read(path, token="tok-cass")[0] == 401    # a daemon can't read recordings
        assert house.read(path, token=None)[0] == 401
        assert house.read(path)[0] == 200
    assert house.call("GET", "/games", token="tok-reader")[0] == 401   # a reader can't play
    assert house.call("POST", "/df/run", {"script": "screen"}, token="tok-reader")[0] == 401
    assert house.call("POST", "/feed", {"kind": "look"}, token="tok-reader")[0] == 401
    # a token in both folders is neither
    (house.readers / "both").write_text("tok-eris\n")
    os.chmod(house.readers / "both", 0o600)
    assert house.read("/live", token="tok-eris")[0] == 401
    assert house.call("GET", "/games", token="tok-eris")[0] == 401


def test_a_reader_token_others_can_read_doesnt_count(house):
    os.chmod(house.readers / "babelr", 0o644)
    assert house.read("/live")[0] == 401
    os.chmod(house.readers / "babelr", 0o600)
    assert house.read("/live")[0] == 200


def test_sessions_list_filters_newest_first(house):
    ids = []
    for tok in ("tok-cass", "tok-eris", "tok-cass"):
        house.call("POST", "/df/run", {"script": "screen"}, token=tok)
        ids.append(house.df.rec.id)
        house.call("POST", "/df/release", {}, token=tok)
    sid = house.call("POST", "/term/start", {"game": "fake"})[1]["session"]
    out = house.read("/rec/sessions")[1]["sessions"]
    assert [m["id"] for m in out] == [sid, ids[2], ids[1], ids[0]]
    assert [m["id"] for m in house.read("/rec/sessions?daemon=cass&game=dwarf_fortress")[1]["sessions"]] \
        == [ids[2], ids[0]]
    assert [m["id"] for m in house.read("/rec/sessions?limit=1")[1]["sessions"]] == [sid]
    assert house.read(f"/rec/{ids[1]}")[1]["daemon"] == "eris"
    assert house.read("/rec/nope")[0] == 404
    assert house.read("/rec/..%2F..%2Fetc")[0] == 404
    assert house.read("/rec/sessions?limit=x")[0] == 400


def test_video_is_served_with_ranges(house):
    house.call("POST", "/df/run", {"script": "screen"})
    rid = recording(house)
    assert house.raw("GET", f"/rec/{rid}/video.mp4", token="tok-reader")[0] == 404   # still recording
    house.call("POST", "/df/release", {})
    body = (house.dir / rid / "video.mp4").read_bytes()
    n = len(body)
    code, hdr, data = house.raw("GET", f"/rec/{rid}/video.mp4", token="tok-reader")
    assert code == 200 and data == body and hdr["Content-Type"] == "video/mp4" and hdr["Accept-Ranges"] == "bytes"
    code, hdr, data = house.raw("GET", f"/rec/{rid}/video.mp4", token="tok-reader", headers={"Range": "bytes=2-5"})
    assert code == 206 and data == body[2:6] and hdr["Content-Range"] == f"bytes 2-5/{n}"
    code, hdr, data = house.raw("GET", f"/rec/{rid}/video.mp4", token="tok-reader", headers={"Range": "bytes=4-"})
    assert code == 206 and data == body[4:]
    code, hdr, data = house.raw("GET", f"/rec/{rid}/video.mp4", token="tok-reader", headers={"Range": "bytes=-3"})
    assert code == 206 and data == body[-3:] and hdr["Content-Range"] == f"bytes {n - 3}-{n - 1}/{n}"
    code, hdr, _ = house.raw("GET", f"/rec/{rid}/video.mp4", token="tok-reader", headers={"Range": f"bytes={n}-"})
    assert code == 416 and hdr["Content-Range"] == f"bytes */{n}"
    assert house.raw("GET", f"/rec/{rid}/video.mp4", token="tok-cass")[0] == 401


def test_the_live_df_screen_is_grabbed_at_most_every_two_seconds(house):
    house.call("POST", "/df/run", {"script": "screen"})
    rid = house.df.rec.id
    grabs = house.tmp / "grab.log"
    code, hdr, data = house.raw("GET", f"/live/{rid}/screen.jpg", token="tok-reader")
    assert code == 200 and hdr["Content-Type"] == "image/jpeg" and data.startswith(b"\xff\xd8")
    for _ in range(5):
        assert house.raw("GET", f"/live/{rid}/screen.jpg", token="tok-reader")[0] == 200
    assert grabs.read_text().count("grab") == 1
    house.clock.t += 2
    house.raw("GET", f"/live/{rid}/screen.jpg", token="tok-reader")
    assert grabs.read_text().count("grab") == 2
    assert house.read(f"/live/{rid}/screen")[0] == 404   # DF's screen is the picture


def test_without_recordings_the_arcade_still_plays(tmp_path):
    df = A.DwarfFortress(None, tmp_path)
    term = A.Terminal({})
    arc = A.Arcade(A.Tokens(tmp_path), df, term)
    with pytest.raises(A.Busy):
        arc.feed("cass", {"kind": "look"})
    with pytest.raises(A.NotFound):
        arc.read("GET", "/live")


@pytest.mark.parametrize("header,size,want", [
    ("bytes=0-0", 10, (0, 0)), ("bytes=5-100", 10, (5, 9)), ("bytes=-20", 10, (0, 9)),
    ("bytes=10-", 10, None), ("bytes=5-2", 10, None), ("bytes=-0", 10, None), ("bytes=-", 10, None),
    ("items=0-1", 10, None), ("bytes=0-1,3-4", 10, None), ("bytes=0-", 0, None),
])
def test_parse_range(header, size, want):
    assert A.parse_range(header, size) == want


# -- opt-in: the real ffmpeg on a scratch Xvfb ------------------------------------------------

def _free_display():
    for n in range(140, 200):
        if not Path(f"/tmp/.X11-unix/X{n}").exists() and not Path(f"/tmp/.X{n}-lock").exists():
            return n
    pytest.skip("no free X display number")


@pytest.mark.skipif(not (os.environ.get("ARCADE_REAL_FFMPEG") and shutil.which("ffmpeg") and shutil.which("Xvfb")),
                    reason="opt-in: ARCADE_REAL_FFMPEG=1, with ffmpeg and Xvfb")
def test_real_ffmpeg_records_two_seconds_of_a_scratch_xvfb(tmp_path):
    n = _free_display()
    xvfb = subprocess.Popen(["Xvfb", f":{n}", "-screen", "0", "640x480x24", "-nolisten", "tcp"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            if Path(f"/tmp/.X11-unix/X{n}").exists():
                break
            time.sleep(0.1)
        rec_cmd = [a.replace(R.DF_DISPLAY, f":{n}").replace(R.DF_SIZE, "640x480") for a in R.DEFAULT_RECORDER]
        grab = [a.replace(R.DF_DISPLAY, f":{n}").replace(R.DF_SIZE, "640x480") for a in R.DEFAULT_GRAB]
        recs = R.Recordings(tmp_path, recorder=rec_cmd, grab=grab)
        rec = recs.start("dwarf_fortress", "cass", video=True)
        assert rec.meta["video"] is True
        jpg = recs.screen_jpg()
        assert jpg and jpg[:2] == b"\xff\xd8"
        time.sleep(2.0)
        recs.end(rec, "released")
        out = tmp_path / rec.id / "video.mp4"
        assert rec.meta["video"] is True and out.stat().st_size > 0
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                "-of", "csv=p=0", str(out)], capture_output=True, text=True)
        assert probe.returncode == 0 and float(probe.stdout.strip()) >= 1.0, probe
    finally:
        xvfb.terminate()
        xvfb.wait(10)
