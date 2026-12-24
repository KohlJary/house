# SPDX-License-Identifier: MIT
"""Recordings of arcade sessions, for watching later (and live) through the read API.

One folder per session under ARCADE_REC_DIR (~/house/games/recordings/<session_id>/):
    meta.json    what, who, when, how it ended, and whether there's video or frames
    feed.jsonl   the vessel's feed events (POST /feed), each with t = seconds since start
    video.mp4    Dwarf Fortress: an ffmpeg x11grab of DF's display for the lease
    frames.jsonl terminal games: {"t", "screen"} each time the screen changes (at most ~4/s)

A session is one DF lease (taken -> released or lapsed) or one terminal session (start -> end).
Recording is a side line: ffmpeg missing or failing is logged and the game goes on, with
video false. The arcade serves everything here to a reader; the reader applies sharing.
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

DF_GAME = "dwarf_fortress"
DF_DISPLAY = ":78"
DF_SIZE = "1280x960"
# {out} is the mp4's path. Stopped by "q" on its stdin, which makes ffmpeg finish the file
# (ffmpeg 8.0 here ignored SIGINT under x11grab, checked 2026-12-24; SIGINT is only the fallback).
DEFAULT_RECORDER = ["ffmpeg", "-loglevel", "error", "-f", "x11grab", "-framerate", "10",
                    "-video_size", DF_SIZE, "-i", DF_DISPLAY, "-c:v", "libx264", "-preset", "veryfast",
                    "-crf", "32", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-y", "{out}"]
# One JPEG of DF's display on stdout.
DEFAULT_GRAB = ["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "x11grab", "-video_size", DF_SIZE,
                "-i", DF_DISPLAY, "-frames:v", "1", "-q:v", "6", "-f", "mjpeg", "-"]
GRAB_EVERY = 2.0          # seconds a live frame is reused: the X server is grabbed at most this often
FRAME_EVERY = 0.25        # a terminal screen is kept at most ~4 times a second
STOP_GRACE = 15.0         # seconds ffmpeg gets to finish the mp4 after "q"
SESSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
MAX_SCREEN = 8000


def log(msg: str) -> None:
    print(f"arcade rec: {msg}", file=sys.stderr, flush=True)


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


class Recording:
    def __init__(self, base: Path, rid: str, game: str, daemon: str, *, video: bool, frames: bool,
                 clock: Callable[[], float], wall: Callable[[], float]):
        self.id, self.dir = rid, base / rid
        self.clock, self.wall = clock, wall
        self.t0 = clock()
        self.lock = threading.Lock()
        self.events = 0
        self.last_frame: Optional[Dict[str, Any]] = None
        self._last_frame_at = -1e9
        self.dir.mkdir(parents=True, exist_ok=True)
        self.meta: Dict[str, Any] = {
            "id": rid, "game": game, "daemon": daemon, "started": _iso(wall()), "ended": None,
            # "no" until the vessel says otherwise: an unknown choice is read as the strictest.
            "sharing": "no", "share_ok": None, "video": video, "frames": frames, "bytes": 0,
            "how_it_ended": None}
        self.write_meta()

    @property
    def open(self) -> bool:
        return self.meta["ended"] is None

    def t(self) -> float:
        return round(self.clock() - self.t0, 3)

    def write_meta(self) -> None:
        tmp = self.dir / "meta.json.tmp"
        tmp.write_text(json.dumps(self.meta, indent=1), encoding="utf-8")
        tmp.replace(self.dir / "meta.json")

    def feed(self, event: Dict[str, Any]) -> Dict[str, Any]:
        """One vessel event as sent, with t (and at, if it came without). Two keys are the
        session's, not the event's: sharing (into meta) and game (which session; see Arcade)."""
        event = dict(event)
        event.pop("game", None)
        sharing = event.pop("sharing", None)
        kind = event.pop("kind")
        line = {"t": self.t(), "at": event.pop("at", None) or _iso(self.wall()), "kind": kind, **event}
        with self.lock:
            meta_changed = False
            if sharing in ("yes", "ask", "no") and sharing != self.meta["sharing"]:
                self.meta["sharing"], meta_changed = sharing, True
            if kind == "end" and "share_ok" in event:
                self.meta["share_ok"] = event["share_ok"] if isinstance(event["share_ok"], bool) else None
                meta_changed = True
            with open(self.dir / "feed.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(line, default=str) + "\n")
            self.events += 1
            if meta_changed:
                self.write_meta()
        return line

    def frame(self, screen: str, *, force: bool = False) -> bool:
        """Keep the screen if it changed, at most every FRAME_EVERY seconds (force: the last
        screen of a call, kept whenever it changed)."""
        screen = screen[:MAX_SCREEN]
        with self.lock:
            if self.last_frame is not None and self.last_frame["screen"] == screen:
                return False
            now = self.clock()
            if not force and now - self._last_frame_at < FRAME_EVERY:
                return False
            self._last_frame_at = now
            self.last_frame = {"t": self.t(), "screen": screen}
            with open(self.dir / "frames.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(self.last_frame) + "\n")
            return True

    def close(self, how: str) -> None:
        with self.lock:
            if not self.open:
                return
            self.meta["ended"] = _iso(self.wall())
            self.meta["how_it_ended"] = how
            self.meta["bytes"] = sum(p.stat().st_size for p in self.dir.iterdir()
                                     if p.is_file() and not p.name.endswith(".tmp"))
            self.write_meta()


class Recordings:
    def __init__(self, base: Path, *, recorder: Optional[Sequence[str]] = DEFAULT_RECORDER,
                 grab: Optional[Sequence[str]] = DEFAULT_GRAB, clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time, grab_every: float = GRAB_EVERY,
                 stop_grace: float = STOP_GRACE):
        self.base = Path(base)
        self.recorder = list(recorder) if recorder else None
        self.grab_cmd = list(grab) if grab else None
        self.clock, self.wall = clock, wall
        self.grab_every, self.stop_grace = grab_every, stop_grace
        self.live: Dict[str, Recording] = {}
        self._proc: Optional[subprocess.Popen] = None     # the one DF recorder
        self._proc_for: Optional[str] = None
        self._lock = threading.Lock()
        self._grab_lock = threading.Lock()
        self._grab: Optional[bytes] = None
        self._grab_at = -1e9

    # -- sessions ------------------------------------------------------------------------------

    def start(self, game: str, daemon: str, *, rid: Optional[str] = None, video: bool = False,
              frames: bool = False) -> Optional[Recording]:
        """A new recording (None if even its folder can't be made: play goes on)."""
        rid = rid or f"{datetime.fromtimestamp(self.wall()).strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
        try:
            self.base.mkdir(parents=True, exist_ok=True)
            rec = Recording(self.base, rid, game, daemon, video=False, frames=frames,
                            clock=self.clock, wall=self.wall)
        except OSError as e:
            log(f"can't record {game} for {daemon}: {e}")
            return None
        with self._lock:
            self.live[rid] = rec
        if video:
            rec.meta["video"] = self._start_video(rec)
            try:
                rec.write_meta()
            except OSError as e:
                log(f"{rid}: meta: {e}")
        return rec

    def end(self, rec: Optional[Recording], how: str) -> None:
        if rec is None:
            return
        with self._lock:
            self.live.pop(rec.id, None)
        if self._proc_for == rec.id:
            ok = self._stop_video()
            out = rec.dir / "video.mp4"
            rec.meta["video"] = bool(ok and out.is_file() and out.stat().st_size > 0)
        try:
            rec.close(how)
        except OSError as e:
            log(f"{rec.id}: can't close: {e}")

    def end_all(self, how: str) -> None:
        with self._lock:
            recs = list(self.live.values())
        for r in recs:
            self.end(r, how)

    def open_for(self, daemon: str) -> List[Recording]:
        with self._lock:
            return [r for r in self.live.values() if r.meta["daemon"] == daemon]

    # -- DF video ------------------------------------------------------------------------------

    def _start_video(self, rec: Recording) -> bool:
        if not self.recorder:
            return False
        if self._proc is not None:     # one recorder at a time
            self._stop_video()
        cmd = [a.replace("{out}", str(rec.dir / "video.mp4")) for a in self.recorder]
        try:
            errlog = open(rec.dir / "recorder.log", "ab")
            try:
                self._proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                              stderr=errlog, start_new_session=True)
            finally:
                errlog.close()
        except OSError as e:
            log(f"{rec.id}: no video: {e}")
            self._proc = None
            return False
        self._proc_for = rec.id
        log(f"{rec.id}: recording (pid {self._proc.pid})")
        return True

    def _stop_video(self) -> bool:
        """"q" on stdin, so ffmpeg writes the mp4's index; then SIGINT, then TERM, then KILL.
        True if it had been running until asked to stop and then finished on its own."""
        p, self._proc, self._proc_for = self._proc, None, None
        if p is None:
            return False
        if p.poll() is not None:
            log(f"the recorder had already stopped (exit {p.returncode})")
            return False
        try:
            p.stdin.write(b"q")
            p.stdin.close()
        except (OSError, ValueError, AttributeError):
            pass
        try:
            p.wait(self.stop_grace)
            return True
        except subprocess.TimeoutExpired:
            pass
        log("the recorder didn't finish on q; SIGINT, then terminating it")
        for step in (lambda: p.send_signal(signal.SIGINT), p.terminate, p.kill):
            try:
                step()
                p.wait(min(5.0, self.stop_grace))
                break
            except subprocess.TimeoutExpired:
                continue
            except ProcessLookupError:
                break
        return False

    def screen_jpg(self) -> Optional[bytes]:
        """DF's display now, as JPEG: grabbed at most every grab_every seconds and shared."""
        if not self.grab_cmd:
            return None
        with self._grab_lock:
            if self._grab is not None and self.clock() - self._grab_at < self.grab_every:
                return self._grab
            try:
                p = subprocess.run(self.grab_cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
                data = p.stdout if p.returncode == 0 and p.stdout[:2] == b"\xff\xd8" else None
                if data is None:
                    log(f"screen grab failed (exit {p.returncode}): {p.stderr[-300:]!r}")
            except (OSError, subprocess.TimeoutExpired) as e:
                log(f"screen grab failed: {e}")
                data = None
            self._grab_at = self.clock()   # a failure waits its turn too: never a grab per request
            self._grab = data
            return data

    def close_stale(self) -> List[str]:
        """At start-up: a session still open on disk was cut off (a crash, a kill). Ended at its
        last write, how_it_ended says so. Never touches a session this process has open."""
        closed = []
        if not self.base.is_dir():
            return closed
        for d in self.base.iterdir():
            mp = d / "meta.json"
            try:
                m = json.loads(mp.read_text(encoding="utf-8"))
                if m.get("ended") is not None or d.name in self.live:
                    continue
                files = [f for f in d.iterdir() if f.is_file() and not f.name.endswith(".tmp")]
                m["ended"] = _iso(max(f.stat().st_mtime for f in files))
                m["how_it_ended"] = "cut off (the arcade stopped without closing it)"
                m["bytes"] = sum(f.stat().st_size for f in files)
                if m.get("video") and not (d / "video.mp4").is_file():
                    m["video"] = False
                tmp = d / "meta.json.tmp"
                tmp.write_text(json.dumps(m, indent=1), encoding="utf-8")
                tmp.replace(mp)
                closed.append(d.name)
            except (OSError, ValueError) as e:
                log(f"{d.name}: can't close a stale session: {e}")
        return closed

    # -- reading -------------------------------------------------------------------------------

    def path(self, rid: str) -> Path:
        if not SESSION_RE.match(rid or ""):
            raise KeyError(rid)
        d = self.base / rid
        if not (d / "meta.json").is_file():
            raise KeyError(rid)
        return d

    def meta(self, rid: str) -> Dict[str, Any]:
        return json.loads((self.path(rid) / "meta.json").read_text(encoding="utf-8"))

    def sessions(self, daemon: Optional[str] = None, game: Optional[str] = None,
                 limit: int = 50) -> List[Dict[str, Any]]:
        out = []
        if self.base.is_dir():
            for d in self.base.iterdir():
                try:
                    m = json.loads((d / "meta.json").read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if (daemon and m.get("daemon") != daemon) or (game and m.get("game") != game):
                    continue
                out.append(m)
        out.sort(key=lambda m: (m.get("started") or "", m.get("id") or ""), reverse=True)
        return out[:max(1, min(int(limit), 500))]

    def lines(self, rid: str, name: str) -> List[Dict[str, Any]]:
        p = self.path(rid) / name
        if not p.is_file():
            return []
        out = []
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue    # a line cut short by a crash; the rest still read
        return out

    def live_one(self, rid: str) -> Recording:
        with self._lock:
            r = self.live.get(rid)
        if r is None:
            raise KeyError(rid)
        return r

    def live_metas(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(r.meta) for r in self.live.values()]


def from_env(env=os.environ, home: Path = Path.home()) -> Recordings:
    base = Path(env.get("ARCADE_REC_DIR") or home / "house/games/recordings").expanduser()
    recs = Recordings(base, recorder=None, grab=None) if env.get("ARCADE_RECORD", "1") == "0" else Recordings(base)
    stale = recs.close_stale()
    if stale:
        log(f"closed {len(stale)} session(s) left open by the last run")
    return recs
