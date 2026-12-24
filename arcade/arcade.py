#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""house-arcade: the house's games, one door for every daemon's vessel.

Cass's vessel runs on the host and Eris's runs in a container; both reach the same
games the same way, over HTTP on this machine (127.0.0.1, or a docker bridge address;
never 0.0.0.0, never a tunnel). Each caller has a bearer token, one file per daemon in
ARCADE_TOKENS_DIR (~/.config/house-arcade/tokens/<daemon>, mode 600).

Dwarf Fortress (DF + DFHack, already running as its own user service):
    GET  /df/status                    is DF answering, and is it free (or yours)
    GET  /df/map                       is a map loaded (DF's own hook file; no call into DF)
    POST /df/run {script, args}        one of the six connector scripts, nothing else:
                                       screen, situation, path, key, click, click_text
    POST /df/release                   give DF back before the lease runs out
  One daemon in DF at a time: the first call takes a lease, every call renews it, and it
  lapses after ARCADE_DF_LEASE seconds (600) without one.

Terminal games (nethack on the host; crawl, cataclysm and angband in the house-roguelikes image):
    GET  /games                        what's here and what's busy
    POST /term/start {game, player?}   a session id and the first screen
    GET  /term/<id>/screen             the screen as text lines, and the cursor
    POST /term/<id>/send {keys}        at most 30 keys: single characters or names (Enter, Esc, ...)
    POST /term/<id>/end                save and leave (SIGHUP; the games save on hangup)
  One session per game at a time. The save name is the caller's daemon name (a token's
  file name), so no daemon can load another's character. An idle session is ended
  (saved) after ARCADE_TERM_IDLE seconds (900).

Recordings (arcade/recordings.py; README "Recordings"): every DF lease and terminal session
is recorded under ARCADE_REC_DIR (~/house/games/recordings): meta.json, feed.jsonl, video.mp4
(DF) or frames.jsonl (terminal games).
    POST /feed {kind, ...}             a daemon's token: a feed event onto its open session
    GET  /rec/..., /live/...           a reader's token only (ARCADE_READERS_DIR,
                                       ~/.config/house-arcade/readers/<name>, mode 600)

The arcade only moves keys and screens. Reading a screen (senses, narration) is the
vessel's job (daemon-core term_game/), so the same senses run locally and through here.

    python3 arcade/arcade.py           serve (systemd: systemd/house-arcade.service)
"""
from __future__ import annotations

import hmac
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ptygame import PtyGame  # noqa: E402
import recordings as rec_mod  # noqa: E402
from recordings import DF_GAME, Recording, Recordings  # noqa: E402

HOME = Path.home()
DEFAULT_PORT = 8096

DAEMON_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
PLAYER_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,30}$")

# -- Dwarf Fortress: the connector's six scripts, checked the way the vessel checks them ----
DF_SCRIPTS = ("screen", "situation", "path", "key", "click", "click_text")
DF_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,47}$")
DF_MAX_KEYS = 30
DF_MAX_LABEL = 80
DF_MAX_COORD = 400

# -- terminal games --------------------------------------------------------------------------
MAX_TERM_KEYS = 30
NAMED_KEYS: Dict[str, bytes] = {
    "Enter": b"\r", "Esc": b"\x1b", "Tab": b"\t", "Backspace": b"\x7f", "Space": b" ",
    "Up": b"\x1b[A", "Down": b"\x1b[B", "Right": b"\x1b[C", "Left": b"\x1b[D",
    **{f"C-{c}": bytes([ord(c) - 96]) for c in "abcdefghijklmnopqrstuvwxyz"},
}
IMAGE = "house-roguelikes"
NETHACK = "/usr/lib/nethack/nethack"
NETHACK_SYSTEM = Path("/var/games/nethack")
NETHACK_FILES = ("nhdat", "symbols", "sysconf", "license")
NETHACK_EMPTY = ("record", "logfile", "perm", "xlogfile")
# A game needs no network, no capabilities and no privilege changes (angband's setgid is
# ignored, so its save and score dirs go to the mounted folder instead).
CONTAINER_LIMITS = ("--network", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                    "--pids-limit", "128", "--memory", "1g")


class ArcadeError(Exception):
    status = 400


class Refused(ArcadeError):
    status = 403


class Busy(ArcadeError):
    status = 409


class NotFound(ArcadeError):
    status = 404


class GameDown(ArcadeError):
    status = 502


# -- tokens ----------------------------------------------------------------------------------

class Tokens:
    """One file per daemon: its name is the daemon, its content the token. Read on each call,
    so a new or removed file counts without a restart."""

    def __init__(self, directory: Path):
        self.dir = Path(directory)

    def daemon_for(self, token: str) -> Optional[str]:
        token = (token or "").strip()
        if not token or not self.dir.is_dir():
            return None
        found = None
        for p in sorted(self.dir.iterdir()):
            if not (p.is_file() and DAEMON_RE.match(p.name)):
                continue
            try:
                want = p.read_text(encoding="utf-8").strip()
            except OSError:
                continue
            if want and hmac.compare_digest(want.encode(), token.encode()):
                found = p.name
        return found


class Readers(Tokens):
    """Reader tokens (~/.config/house-arcade/readers/<name>, mode 600): the read API only
    (/rec, /live), and nothing else. A file anyone but its owner can read doesn't count."""

    def daemon_for(self, token: str) -> Optional[str]:
        name = super().daemon_for(token)
        if name and (self.dir / name).stat().st_mode & 0o077:
            sys.stderr.write(f"arcade: reader token {name} is readable by others; chmod 600 it\n")
            return None
        return name


@dataclass
class Blob:
    """A reply that isn't JSON: bytes, or a file (served with Range)."""
    ctype: str
    data: Optional[bytes] = None
    path: Optional[Path] = None


# -- Dwarf Fortress --------------------------------------------------------------------------

def df_args(script: str, args: Sequence[Any]) -> List[str]:
    """The arguments a script may take, or ArcadeError. Exactly what a player can do."""
    if script not in DF_SCRIPTS:
        raise ArcadeError(f"not a connector script: {script!r} (one of {', '.join(DF_SCRIPTS)})")
    if not isinstance(args, (list, tuple)):
        raise ArcadeError("args is a list")
    args = list(args)
    if script in ("screen", "situation"):
        if args:
            raise ArcadeError(f"{script} takes no arguments")
        return []
    if script in ("path", "click_text"):
        if len(args) != 1:
            raise ArcadeError(f"{script} takes one label")
        label = " ".join(str(args[0]).split())
        if not label or len(label) > DF_MAX_LABEL or not label.isprintable():
            raise ArcadeError(f"a label is 1-{DF_MAX_LABEL} printable characters")
        return [label]
    if script == "key":
        keys = [str(k).strip() for k in args]
        if not 1 <= len(keys) <= DF_MAX_KEYS:
            raise ArcadeError(f"1-{DF_MAX_KEYS} keys")
        bad = [k for k in keys if not DF_KEY_RE.match(k)]
        if bad:
            raise ArcadeError(f"not DF interface key names: {bad}")
        return keys
    if script != "click":
        raise ArcadeError(f"not a connector script: {script!r}")
    if len(args) != 2:
        raise ArcadeError("click takes x and y")
    try:
        x, y = int(args[0]), int(args[1])
    except (TypeError, ValueError):
        raise ArcadeError("click takes whole numbers") from None
    if not (0 <= x < DF_MAX_COORD and 0 <= y < DF_MAX_COORD):
        raise ArcadeError("off the screen")
    return [str(x), str(y)]


class DwarfFortress:
    def __init__(self, command: Optional[Sequence[str]], lua_dir: Path, *, timeout: float = 30.0,
                 lease_seconds: float = 600.0, clock: Callable[[], float] = time.monotonic,
                 recordings: Optional[Recordings] = None):
        self.command = list(command) if command else None
        self.recordings = recordings
        self.rec: Optional[Recording] = None   # the lease's recording
        self.lua_dir = Path(lua_dir)
        self.timeout = timeout
        self.lease_seconds = lease_seconds
        self.clock = clock
        self.holder: Optional[str] = None
        self.until = 0.0
        self._lock = threading.Lock()

    def _holder(self) -> Optional[str]:
        if self.holder and self.clock() >= self.until:
            self.holder = None
            self._end_rec("lease expired")
        return self.holder

    def _end_rec(self, how: str) -> None:
        rec, self.rec = self.rec, None
        if rec is not None and self.recordings is not None:
            try:
                self.recordings.end(rec, how)
            except Exception as e:   # recording never stops play
                rec_mod.log(f"DF recording didn't close: {e}")

    def reap(self) -> None:
        """Notice a lapsed lease (and so stop its recording) without waiting for a call."""
        with self._lock:
            self._holder()

    def close(self, how: str = "arcade stopped") -> None:
        with self._lock:
            self.holder = None
            self._end_rec(how)

    def _exec(self, script: str, args: List[str], timeout: Optional[float] = None) -> Dict[str, Any]:
        if not self.command:
            raise GameDown("no dfhack-run here (ARCADE_DFHACK_RUN, DF_DFHACK_RUN or DF_HOME)")
        lua = self.lua_dir / f"{script}.lua"
        if not lua.is_file():
            raise GameDown(f"the connector script {script}.lua isn't in {self.lua_dir}")
        cmd = self.command + ["lua", "-f", str(lua), *args]
        cwd = str(Path(self.command[-1]).parent) if Path(self.command[-1]).exists() else None
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout or self.timeout, cwd=cwd)
        except FileNotFoundError as e:
            raise GameDown(f"dfhack-run not found: {e}") from e
        except subprocess.TimeoutExpired:
            raise GameDown(f"dfhack-run timed out ({script})") from None
        return {"returncode": p.returncode, "stdout": p.stdout or "", "stderr": p.stderr or ""}

    def run(self, daemon: str, script: str, args: Sequence[Any]) -> Dict[str, Any]:
        args = df_args(script, args)
        with self._lock:
            holder = self._holder()
            if holder and holder != daemon:
                raise Busy("someone else is in Dwarf Fortress right now")
            out = self._exec(script, args)
            self.holder, self.until = daemon, self.clock() + self.lease_seconds
            if holder is None and self.recordings is not None:   # a new lease: a new recording
                self._end_rec("lease ended")
                try:
                    self.rec = self.recordings.start(DF_GAME, daemon, video=True)
                except Exception as e:
                    rec_mod.log(f"DF recording didn't start: {e}")
            return out

    def status(self, daemon: str) -> Dict[str, Any]:
        """Up (DF answers screen.lua, read-only, nothing returned) and free for this caller."""
        with self._lock:
            holder = self._holder()
            free = holder in (None, daemon)
            try:
                up = self._exec("screen", [], timeout=5.0)["returncode"] == 0
            except GameDown:
                up = False
            return {"up": up, "free": free, "yours": holder == daemon}

    def map_state(self) -> Dict[str, Any]:
        """DF's map state from the house-state.txt its onMapLoad/onMapUnload hooks write (DF_HOME's
        dfhack-config/scripts/house-state.lua): no call into DF, so a vessel can wait out a load
        without slowing it. known False when there's no hook file."""
        try:
            word, at = (Path(self.command[-1]).parent / "house-state.txt").read_text().split()[:2]
            return {"known": True, "map": word == "map", "at": int(at)}
        except (TypeError, OSError, ValueError, IndexError):
            return {"known": False, "map": False, "at": 0}

    def release(self, daemon: str) -> bool:
        with self._lock:
            if self._holder() == daemon:
                self.holder = None
                self._end_rec("released")
                return True
            return False


# -- terminal games --------------------------------------------------------------------------

def encode_keys(keys: Any) -> List[bytes]:
    """A string is its characters; a list is keys, each one character or a name in NAMED_KEYS."""
    if isinstance(keys, str):
        keys = list(keys)
    if not isinstance(keys, list) or not keys:
        raise ArcadeError("keys: a string, or a list of keys")
    if len(keys) > MAX_TERM_KEYS:
        raise ArcadeError(f"at most {MAX_TERM_KEYS} keys at a time")
    out = []
    for k in keys:
        k = str(k)
        if k in NAMED_KEYS:
            out.append(NAMED_KEYS[k])
        elif len(k) == 1 and 32 <= ord(k) < 127:
            out.append(k.encode())
        else:
            raise ArcadeError(f"not a key: {k!r} (one printable character, or one of "
                              f"{', '.join(n for n in NAMED_KEYS if not n.startswith('C-'))}, C-a..C-z)")
    return out


@dataclass
class Manifest:
    name: str
    argv: Callable[[str, str], List[str]]           # (daemon, player) -> argv
    available: Callable[[], bool] = lambda: True
    stop: Optional[Callable[[str], None]] = None   # (daemon) -> None, before the pty closes
    env: Dict[str, str] = field(default_factory=dict)


def nethack_playground(home: Path) -> Path:
    """One playground for the house: bones left by one daemon turn up in another's game."""
    home.mkdir(parents=True, exist_ok=True)
    for name in NETHACK_FILES:
        src = NETHACK_SYSTEM / name
        if not (home / name).exists() and src.exists():
            shutil.copy(src, home / name)
    (home / "save").mkdir(exist_ok=True)
    for name in NETHACK_EMPTY:
        (home / name).touch()
    return home


def container_name(game: str, daemon: str) -> str:
    return f"house-arcade-{game}-{daemon}"


def _docker_stop(game: str) -> Callable[[str], None]:
    def stop(daemon: str) -> None:
        name = container_name(game, daemon)
        subprocess.run(["docker", "kill", "--signal", "HUP", name], capture_output=True, timeout=20)
        for _ in range(50):
            p = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", name],
                               capture_output=True, text=True, timeout=20)
            if p.returncode != 0 or p.stdout.strip() != "true":
                return
            time.sleep(0.2)
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=30)
    return stop


def default_manifests(games_dir: Path, *, image: str = IMAGE, nethack: str = NETHACK) -> Dict[str, Manifest]:
    def nethack_argv(daemon: str, player: str) -> List[str]:
        return [nethack, "-d", str(nethack_playground(games_dir / "nethack")), "-u", player]

    def in_box(game: str, mounts: Dict[str, str], prepare: Callable[[Path], None],
               cmd: Callable[[str], List[str]]) -> Callable[[str, str], List[str]]:
        """mounts: a subfolder of the daemon's own folder ("" for the folder itself) -> a path
        in the box. Everything the game keeps lands in ~/house/games/<game>/<daemon>."""
        def argv(daemon: str, player: str) -> List[str]:
            d = games_dir / game / daemon
            d.mkdir(parents=True, exist_ok=True)
            prepare(d)
            vols = []
            for sub, inside in mounts.items():
                src = d / sub if sub else d
                src.mkdir(parents=True, exist_ok=True)
                vols += ["-v", f"{src}:{inside}"]
            return ["docker", "run", "--rm", "-i", "-t", "--name", container_name(game, daemon),
                    *CONTAINER_LIMITS, "-e", "TERM=xterm", "-e", "COLUMNS=80", "-e", "LINES=24",
                    *vols, image, *cmd(player)]
        return argv

    def angband_dirs(d: Path) -> None:
        for sub in ("save", "user", "apex"):
            (d / sub).mkdir(exist_ok=True)

    def have_image() -> bool:
        if not shutil.which("docker"):
            return False
        try:
            return subprocess.run(["docker", "image", "inspect", image], capture_output=True,
                                  timeout=10).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    box = "/home/player"
    return {
        "nethack": Manifest("nethack", nethack_argv, available=lambda: os.access(nethack, os.X_OK)),
        "crawl": Manifest("crawl", in_box("crawl", {"": f"{box}/.crawl"}, lambda d: None,
                                          lambda p: ["crawl", "-name", p]),
                          available=have_image, stop=_docker_stop("crawl")),
        # Cataclysm: DDA (Debian 0.F, curses) keeps its worlds and saves under ~/.local/share and
        # its options under ~/.config; the character is named in the game, the folder is the daemon's.
        "cataclysm": Manifest("cataclysm", in_box("cataclysm", {"share": f"{box}/.local/share",
                                                                "config": f"{box}/.config"},
                                                  lambda d: None, lambda p: ["cataclysm"]),
                              available=have_image, stop=_docker_stop("cataclysm")),
        "angband": Manifest("angband", in_box("angband", {"": f"{box}/angband"}, angband_dirs,
                                              lambda p: ["angband", f"-u{p}", "-mgcu",
                                                         f"-dsave={box}/angband/save",
                                                         f"-duser={box}/angband/user",
                                                         f"-dapex={box}/angband/apex"]),
                            available=have_image, stop=_docker_stop("angband")),
    }


@dataclass
class TermSession:
    id: str
    game: str
    daemon: str
    player: str
    pty: PtyGame
    started: float
    last: float
    rec: Optional[Recording] = None


class Terminal:
    def __init__(self, manifests: Dict[str, Manifest], *, idle_seconds: float = 900.0,
                 clock: Callable[[], float] = time.monotonic, settle: float = 2.0,
                 recordings: Optional[Recordings] = None):
        self.manifests = manifests
        self.recordings = recordings
        self.idle_seconds = idle_seconds
        self.clock = clock
        self.settle = settle
        self.sessions: Dict[str, TermSession] = {}
        self._lock = threading.Lock()

    def games(self, daemon: str) -> Dict[str, Any]:
        with self._lock:
            out = {}
            for name, m in self.manifests.items():
                s = self._by_game(name)
                try:
                    ok = bool(m.available())
                except Exception:
                    ok = False
                out[name] = {"available": ok, "busy": bool(s and s.daemon != daemon),
                             "yours": s.id if s and s.daemon == daemon else None}
            return out

    def _by_game(self, game: str) -> Optional[TermSession]:
        for s in self.sessions.values():
            if s.game == game:
                return s
        return None

    def _mine(self, daemon: str, sid: str) -> TermSession:
        s = self.sessions.get(sid)
        if not s:
            raise NotFound("no such session (it may have been ended for being idle)")
        if s.daemon != daemon:
            raise Refused("that session isn't yours")
        return s

    @staticmethod
    def _screen(s: TermSession) -> Dict[str, Any]:
        lines, cursor = s.pty.screen()
        if s.rec is not None:
            Terminal._frame(s, lines, force=True)
        return {"session": s.id, "game": s.game, "lines": lines, "cursor": list(cursor), "alive": s.pty.alive}

    @staticmethod
    def _frame(s: TermSession, lines: Optional[List[str]] = None, force: bool = False) -> None:
        if s.rec is None:
            return
        try:
            s.rec.frame("\n".join(lines if lines is not None else s.pty.screen()[0]), force=force)
        except Exception as e:   # recording never stops play
            rec_mod.log(f"{s.id}: frame not kept: {e}")

    def start(self, daemon: str, game: str, player: Optional[str] = None) -> Dict[str, Any]:
        m = self.manifests.get(game)
        if not m:
            raise NotFound(f"no game {game!r} (here: {', '.join(self.manifests)})")
        name = daemon.capitalize()
        if player:
            if not PLAYER_RE.match(str(player)) or str(player).lower() != daemon:
                raise Refused(f"the save name is the daemon's own ({name})")
            name = str(player)
        with self._lock:
            s = self._by_game(game)
            if s and s.daemon != daemon:
                raise Busy(f"someone else is playing {game} right now")
            if s:
                s.last = self.clock()
                return {**self._screen(s), "resumed": True}
            if not m.available():
                raise GameDown(f"{game} isn't available here")
            g = PtyGame(m.argv(daemon, name), env=m.env)
            now = self.clock()
            s = TermSession(uuid.uuid4().hex[:12], game, daemon, name, g, now, now)
            if self.recordings is not None:
                try:
                    s.rec = self.recordings.start(game, daemon, rid=s.id, frames=True)
                except Exception as e:
                    rec_mod.log(f"{s.id}: not recorded: {e}")
            self.sessions[s.id] = s
        g.pump(self.settle, 0.4)
        return {**self._screen(s), "resumed": False}

    def screen(self, daemon: str, sid: str) -> Dict[str, Any]:
        with self._lock:
            s = self._mine(daemon, sid)
            s.last = self.clock()
        s.pty.pump(0.2, 0.05)
        return self._screen(s)

    def send(self, daemon: str, sid: str, keys: Any) -> Dict[str, Any]:
        data = encode_keys(keys)
        with self._lock:
            s = self._mine(daemon, sid)
            s.last = self.clock()
        for k in data:   # one at a time, so an Esc isn't read as Alt+ the next key
            s.pty.write(k)
            s.pty.pump(0.3, 0.05)
            self._frame(s)
        s.pty.pump(1.0)
        return self._screen(s)

    def end(self, daemon: str, sid: str) -> Dict[str, Any]:
        with self._lock:
            s = self._mine(daemon, sid)
            del self.sessions[sid]
        return self._close(s, "ended")

    def _close(self, s: TermSession, how: str) -> Dict[str, Any]:
        was_alive = s.pty.alive
        if s.rec is not None:
            self._frame(s, force=True)
        m = self.manifests.get(s.game)
        if was_alive and m and m.stop:
            try:
                m.stop(s.daemon)
            except Exception:
                pass
            s.pty.wait(5.0)
        s.pty.close()
        if s.rec is not None and self.recordings is not None:
            try:
                self.recordings.end(s.rec, how if was_alive else f"{how} (the game had exited)")
            except Exception as e:
                rec_mod.log(f"{s.id}: recording didn't close: {e}")
        return {"ended": True, "was_running": was_alive, "exit_status": s.pty.exit_status}

    def reap(self) -> List[str]:
        """End (and so save) sessions nobody has touched for idle_seconds."""
        now = self.clock()
        with self._lock:
            idle = [s for s in self.sessions.values() if now - s.last >= self.idle_seconds]
            for s in idle:
                del self.sessions[s.id]
        for s in idle:
            self._close(s, "idle")
        return [s.id for s in idle]

    def close_all(self) -> None:
        with self._lock:
            all_ = list(self.sessions.values())
            self.sessions.clear()
        for s in all_:
            self._close(s, "arcade stopped")


# -- HTTP ------------------------------------------------------------------------------------

MAX_BODY = 64 * 1024
FEED_KINDS = ("look", "act", "note", "end")
READ_ROUTES = ("rec", "live")


class Arcade:
    def __init__(self, tokens: Tokens, df: DwarfFortress, term: Terminal, *,
                 readers: Optional[Tokens] = None, recordings: Optional[Recordings] = None):
        self.tokens, self.df, self.term = tokens, df, term
        self.readers, self.recordings = readers, recordings

    # -- the feed in (a daemon's token) --------------------------------------------------------

    def feed(self, daemon: str, body: Dict[str, Any]) -> Dict[str, Any]:
        """A vessel's feed event onto the caller's open session. body["game"] says which when a
        daemon has DF and a terminal game open at once ("dwarf_fortress", a game's name, or
        "term_game" for whichever terminal game); without it, the newest open session."""
        if body.get("kind") not in FEED_KINDS:
            raise ArcadeError(f"kind: one of {', '.join(FEED_KINDS)}")
        game = str(body.get("game") or "")
        with self.df._lock:
            df_rec = self.df.rec if self.df._holder() == daemon else None
        with self.term._lock:
            term_recs = [s.rec for s in self.term.sessions.values() if s.daemon == daemon and s.rec]
        if game == DF_GAME:
            open_ = [df_rec] if df_rec else []
        elif game:
            open_ = [r for r in term_recs if r.meta["game"] == game] or (term_recs if game == "term_game" else [])
        else:
            open_ = term_recs + ([df_rec] if df_rec else [])
        if not open_:
            raise Busy("no open session of yours to feed (take DF's lease or start a game first)")
        rec = max(open_, key=lambda r: r.t0)
        line = rec.feed(body)
        return {"session": rec.id, "t": line["t"]}

    # -- the read API (a reader's token) -------------------------------------------------------

    def read(self, method: str, path: str) -> Any:
        from urllib.parse import parse_qs, urlsplit
        if method not in ("GET", "HEAD"):
            raise NotFound(f"no {method} {path}")
        recs = self.recordings
        if recs is None:
            raise NotFound("nothing is recorded here")
        u = urlsplit(path)
        q = {k: v[-1] for k, v in parse_qs(u.query).items()}
        parts = [p for p in u.path.split("/") if p]
        try:
            if parts == ["rec", "sessions"]:
                try:
                    limit = int(q.get("limit") or 50)
                except ValueError:
                    raise ArcadeError("limit is a number") from None
                return {"sessions": recs.sessions(q.get("daemon") or None, q.get("game") or None, limit)}
            if parts[:1] == ["rec"] and len(parts) in (2, 3):
                rid = parts[1]
                if len(parts) == 2:
                    return recs.meta(rid)
                if parts[2] == "feed":
                    return {"events": recs.lines(rid, "feed.jsonl")}
                if parts[2] == "frames":
                    return {"frames": recs.lines(rid, "frames.jsonl")}
                if parts[2] == "video.mp4":
                    if rid in recs.live:
                        raise NotFound("still recording: the video is there once the session ends")
                    f = recs.path(rid) / "video.mp4"
                    if not f.is_file():
                        raise NotFound("no video for this session")
                    return Blob("video/mp4", path=f)
            if parts == ["live"]:
                return {"sessions": recs.live_metas()}
            if parts[:1] == ["live"] and len(parts) == 3:
                r = recs.live_one(parts[1])
                if parts[2] == "screen.jpg":
                    if r.meta["game"] != DF_GAME:
                        raise NotFound("a terminal game has no picture: /live/<id>/screen")
                    data = recs.screen_jpg()
                    if not data:
                        raise GameDown("no frame of DF's screen right now")
                    return Blob("image/jpeg", data=data)
                if parts[2] == "screen":
                    if r.meta["game"] == DF_GAME:
                        raise NotFound("DF's screen is a picture: /live/<id>/screen.jpg")
                    return r.last_frame or {"t": None, "screen": None}
                if parts[2] == "feed":
                    try:
                        since = max(0, int(q.get("since") or 0))
                    except ValueError:
                        raise ArcadeError("since is a number") from None
                    events = recs.lines(r.id, "feed.jsonl")
                    return {"events": events[since:], "next": len(events)}
        except KeyError:
            raise NotFound("no such session") from None
        raise NotFound(f"no {method} {path}")

    def handle(self, method: str, path: str, daemon: str, body: Dict[str, Any]) -> Dict[str, Any]:
        parts = [p for p in path.split("?")[0].split("/") if p]
        if method == "GET" and parts == ["games"]:
            return {"daemon": daemon, "df": self.df.status(daemon), "term": self.term.games(daemon)}
        if method == "POST" and parts == ["feed"]:
            return self.feed(daemon, body)
        if parts[:1] == ["df"]:
            if method == "GET" and parts == ["df", "status"]:
                return self.df.status(daemon)
            if method == "GET" and parts == ["df", "map"]:
                return self.df.map_state()
            if method == "POST" and parts == ["df", "run"]:
                return self.df.run(daemon, str(body.get("script") or ""), body.get("args") or [])
            if method == "POST" and parts == ["df", "release"]:
                return {"released": self.df.release(daemon)}
        if parts[:1] == ["term"]:
            if method == "POST" and parts == ["term", "start"]:
                return self.term.start(daemon, str(body.get("game") or ""), body.get("player"))
            if len(parts) == 3:
                sid, verb = parts[1], parts[2]
                if method == "GET" and verb == "screen":
                    return self.term.screen(daemon, sid)
                if method == "POST" and verb == "send":
                    return self.term.send(daemon, sid, body.get("keys"))
                if method == "POST" and verb == "end":
                    return self.term.end(daemon, sid)
        raise NotFound(f"no {method} {path}")


def make_handler(arcade: Arcade):
    class Handler(BaseHTTPRequestHandler):
        server_version = "house-arcade"

        def log_message(self, fmt, *args):   # one line per call, no bodies
            sys.stderr.write("arcade %s %s\n" % (self.address_string(), fmt % args))

        def _reply(self, status: int, data: Dict[str, Any]) -> None:
            raw = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _blob(self, blob: Blob, head: bool) -> None:
            if blob.data is not None:
                self.send_response(200)
                self.send_header("Content-Type", blob.ctype)
                self.send_header("Content-Length", str(len(blob.data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                if not head:
                    self.wfile.write(blob.data)
                return
            size = blob.path.stat().st_size
            start, end, status = 0, size - 1, 200
            rng = self.headers.get("Range")
            if rng:
                r = parse_range(rng, size)
                if r is None:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                start, end, status = r[0], r[1], 206
            self.send_response(status)
            self.send_header("Content-Type", blob.ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if head:
                return
            with open(blob.path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(left, 256 * 1024))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)

        def _serve_read(self, method: str, token: str) -> None:
            # A reader token only: a daemon's token (or one that's in both folders) isn't one.
            name = arcade.readers.daemon_for(token) if arcade.readers is not None else None
            if not name or arcade.tokens.daemon_for(token):
                return self._reply(401, {"error": "a reader's bearer token, please"})
            try:
                out = arcade.read(method, self.path)
            except ArcadeError as e:
                return self._reply(e.status, {"error": str(e)})
            except Exception as e:
                return self._reply(500, {"error": f"{type(e).__name__}: {e}"})
            try:
                if isinstance(out, Blob):
                    self._blob(out, method == "HEAD")
                else:
                    self._reply(200, out)
            except (BrokenPipeError, ConnectionResetError):
                pass   # a player that seeks hangs up on the old range

        def _serve(self, method: str) -> None:
            auth = self.headers.get("Authorization") or ""
            token = auth[7:] if auth.startswith("Bearer ") else ""
            first = [p for p in self.path.split("?")[0].split("/") if p][:1]
            if first and first[0] in READ_ROUTES:
                return self._serve_read(method, token)
            daemon = arcade.tokens.daemon_for(token)
            if daemon and arcade.readers is not None and arcade.readers.daemon_for(token):
                daemon = None   # a token in both folders is neither
            if not daemon:
                return self._reply(401, {"error": "a daemon's bearer token, please"})
            body: Dict[str, Any] = {}
            if method == "POST":
                n = int(self.headers.get("Content-Length") or 0)
                if n > MAX_BODY:
                    return self._reply(413, {"error": "too big"})
                try:
                    body = json.loads(self.rfile.read(n) or b"{}")
                    if not isinstance(body, dict):
                        raise ValueError
                except ValueError:
                    return self._reply(400, {"error": "a JSON object, please"})
            try:
                self._reply(200, arcade.handle(method, self.path, daemon, body))
            except ArcadeError as e:
                self._reply(e.status, {"error": str(e)})
            except Exception as e:   # the service stays up; the caller hears why
                self._reply(500, {"error": f"{type(e).__name__}: {e}"})

        def do_GET(self):
            self._serve("GET")

        def do_POST(self):
            self._serve("POST")

        def do_HEAD(self):
            first = [p for p in self.path.split("?")[0].split("/") if p][:1]
            if first and first[0] in READ_ROUTES:
                auth = self.headers.get("Authorization") or ""
                return self._serve_read("HEAD", auth[7:] if auth.startswith("Bearer ") else "")
            self._reply(404, {"error": "no HEAD here"})

    return Handler


def parse_range(header: str, size: int) -> Optional[Tuple[int, int]]:
    """One byte range (bytes=a-b, a-, -n) within size, or None (416)."""
    m = re.fullmatch(r"\s*bytes=(\d*)-(\d*)\s*", header)
    if not m or (not m.group(1) and not m.group(2)) or size == 0:
        return None
    a, b = m.group(1), m.group(2)
    if not a:
        n = int(b)
        if n == 0:
            return None
        return max(0, size - n), size - 1
    start = int(a)
    end = min(int(b), size - 1) if b else size - 1
    if start >= size or end < start:
        return None
    return start, end


def check_bind(addr: str) -> str:
    """Loopback or a private (docker bridge) address; never 0.0.0.0 or ::."""
    ip = ipaddress.ip_address(addr.strip())
    if ip.is_unspecified:
        raise ValueError(f"{addr}: the arcade never listens on every interface")
    if not (ip.is_loopback or ip.is_private):
        raise ValueError(f"{addr}: loopback or a docker bridge address only")
    return str(ip)


def find_dfhack_run() -> Optional[List[str]]:
    for var in ("ARCADE_DFHACK_RUN", "DF_DFHACK_RUN"):
        p = os.environ.get(var, "").strip()
        if p:
            return [p] if Path(p).exists() else None
    home = Path(os.environ.get("DF_HOME", "").strip() or HOME / ".local/share/daemon-core/dwarf-fortress")
    p = home.expanduser() / "game" / "dfhack-run"
    return [str(p)] if p.exists() else None


def from_env() -> Tuple[Arcade, List[str], int]:
    e = os.environ.get
    tokens = Tokens(Path(e("ARCADE_TOKENS_DIR") or HOME / ".config/house-arcade/tokens").expanduser())
    lua = Path(e("ARCADE_DF_LUA_DIR") or HOME / "house/src/vessel/backend/dwarf_fortress/lua").expanduser()
    readers = Readers(Path(e("ARCADE_READERS_DIR") or HOME / ".config/house-arcade/readers").expanduser())
    recs = rec_mod.from_env(os.environ, HOME)
    df = DwarfFortress(find_dfhack_run(), lua, lease_seconds=float(e("ARCADE_DF_LEASE") or 600),
                       recordings=recs)
    games = Path(e("ARCADE_GAMES_DIR") or HOME / "house/games").expanduser()
    term = Terminal(default_manifests(games, image=e("ARCADE_IMAGE") or IMAGE,
                                      nethack=e("ARCADE_NETHACK") or NETHACK),
                    idle_seconds=float(e("ARCADE_TERM_IDLE") or 900), recordings=recs)
    binds = [check_bind(a) for a in (e("ARCADE_BIND") or "127.0.0.1").split(",") if a.strip()]
    return (Arcade(tokens, df, term, readers=readers, recordings=recs), binds,
            int(e("ARCADE_PORT") or DEFAULT_PORT))


def serve(arcade: Arcade, binds: List[str], port: int) -> List[ThreadingHTTPServer]:
    servers = []
    for addr in binds:
        srv = ThreadingHTTPServer((check_bind(addr), port), make_handler(arcade))
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
    return servers


def main() -> int:
    arcade, binds, port = from_env()
    servers = serve(arcade, binds, port)
    print(f"house-arcade on {', '.join(f'{b}:{port}' for b in binds)}; tokens in {arcade.tokens.dir}",
          file=sys.stderr, flush=True)
    try:
        tick = 0
        while True:
            time.sleep(5)
            arcade.df.reap()        # a lapsed lease stops its recording within 5s
            tick += 1
            if tick % 6 == 0:
                arcade.term.reap()
    except KeyboardInterrupt:
        pass
    finally:
        arcade.term.close_all()
        arcade.df.close()
        for s in servers:
            s.shutdown()
    return 0


if __name__ == "__main__":
    import signal

    def _stop(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _stop)   # systemd stop: save every running game first
    raise SystemExit(main())
