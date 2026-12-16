#!/usr/bin/env python3
"""The visitor door: a page anyone can open, a short talk with this house's daemon, and
a download button at the end (Plans 579ee83a, "Try before you install").

It's the only part of the house a stranger reaches. It serves one page and passes each
turn to the vessel's visitor door (POST /visitor/turn) with a token that reaches nothing
else. The vessel answers from the daemon's public self (no memories, no tools) and caps
turns per visit and per day; this adds caps per visitor address:

  DOOR_VISITS_PER_ADDRESS   new visits from one address a day (default 3)
  DOOR_TURNS_PER_ADDRESS    turns from one address a day (default 30)

Nothing a visitor says is written anywhere; the counts live in memory and reset each day.
DOOR_TRUST_PROXY=1 reads the visitor's address from X-Forwarded-For (set it only behind a
proxy you run, or every visitor can pick their own address).

Started by `./house door on` (compose profile "door"); stdlib only.
"""
from __future__ import annotations

import json
import os
import threading
import urllib.error
import urllib.request
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAX_BODY = 32_000
PAGES = {"/": ("index.html", "text/html; charset=utf-8"),
         "/door.js": ("door.js", "text/javascript; charset=utf-8"),
         "/door.css": ("door.css", "text/css; charset=utf-8")}
HEADERS = {
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


def _int(name: str, default: int, env=os.environ) -> int:
    try:
        v = int(env.get(name, "") or default)
    except ValueError:
        return default
    return v if v > 0 else default


class Limits:
    """Per-address counts for today, in memory only."""

    def __init__(self, visits: int, turns: int, today=date.today):
        self.visits, self.turns, self.today = visits, turns, today
        self._day = None
        self._seen: dict[str, list[int]] = {}
        self._lock = threading.Lock()

    def take(self, addr: str, new_visit: bool) -> str | None:
        """Count one turn from addr; a line for the visitor if it's over, else None."""
        with self._lock:
            if self._day != self.today():
                self._day, self._seen = self.today(), {}
            visits, turns = self._seen.get(addr, [0, 0])
            if new_visit and visits >= self.visits:
                return "That's all the visits for today. Come back tomorrow."
            if turns >= self.turns:
                return "That's all the talking for today. Come back tomorrow."
            self._seen[addr] = [visits + (1 if new_visit else 0), turns + 1]
            return None


class Vessel:
    def __init__(self, url: str, token: str, download_url: str, opener=urllib.request.urlopen):
        self.url, self.token, self.download_url, self.opener = url.rstrip("/"), token, download_url, opener

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        req = urllib.request.Request(
            self.url + path, method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        with self.opener(req, timeout=90) as r:
            return json.loads(r.read() or b"{}")

    def status(self) -> dict:
        try:
            s = self._call("GET", "/visitor/status")
        except (urllib.error.URLError, OSError, ValueError):
            return {"open": False, "download_url": self.download_url}
        keep = ("open", "daemon_name", "turns_per_visit", "max_message_chars")
        return {**{k: s.get(k) for k in keep}, "open": bool(s.get("open")) and s.get("turns_left_today", 0) > 0,
                "download_url": self.download_url}

    def turn(self, message: str, history: list) -> dict:
        try:
            r = self._call("POST", "/visitor/turn", {"message": message, "history": history})
        except (urllib.error.URLError, OSError, ValueError):
            return {"ok": False, "closed": "Nobody's answering right now. Try again in a bit."}
        if r.get("ok"):
            return {"ok": True, "reply": str(r.get("reply") or ""), "turns_left": int(r.get("turns_left") or 0)}
        return {"ok": False, "closed": str(r.get("closed") or "The door's closed right now.")}


def make_handler(vessel: Vessel, limits: Limits, trust_proxy: bool):
    class Door(BaseHTTPRequestHandler):
        server_version = "door"
        sys_version = ""

        def log_message(self, fmt, *args):  # no addresses, no paths with words in them
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in HEADERS.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj: dict) -> None:
            self._send(code, json.dumps(obj).encode(), "application/json")

        def _addr(self) -> str:
            if trust_proxy:
                fwd = self.headers.get("X-Forwarded-For", "")
                if fwd:
                    return fwd.split(",")[0].strip()
            return self.client_address[0]

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == "/status":
                return self._json(200, vessel.status())
            if path == "/health":
                return self._json(200, {"ok": True})
            page = PAGES.get(path)
            if not page:
                return self._json(404, {"error": "not here"})
            self._send(200, (HERE / page[0]).read_bytes(), page[1])

        def do_POST(self):
            if self.path != "/turn":
                return self._json(404, {"error": "not here"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if not 0 < n <= MAX_BODY:
                return self._json(413, {"ok": False, "closed": "That's too much to send at once."})
            try:
                body = json.loads(self.rfile.read(n))
                message, history = str(body.get("message") or ""), body.get("history") or []
                if not isinstance(history, list):
                    raise ValueError
            except (ValueError, AttributeError):
                return self._json(400, {"ok": False, "closed": "That didn't come through right."})
            over = limits.take(self._addr(), new_visit=not history)
            if over:
                return self._json(200, {"ok": False, "closed": over})
            self._json(200, vessel.turn(message, history))

    return Door


def main(env=os.environ) -> None:
    token = env.get("DOOR_VESSEL_TOKEN", "")
    if not token:
        raise SystemExit("No DOOR_VESSEL_TOKEN: start the door with ./house door on.")
    vessel = Vessel(env.get("VESSEL_URL", "http://vessel:8000"), token,
                    env.get("DOOR_DOWNLOAD_URL") or "https://github.com/KohlJary/house")
    limits = Limits(_int("DOOR_VISITS_PER_ADDRESS", 3, env), _int("DOOR_TURNS_PER_ADDRESS", 30, env))
    port = _int("DOOR_LISTEN_PORT", 3100, env)
    srv = ThreadingHTTPServer(("0.0.0.0", port), make_handler(vessel, limits, env.get("DOOR_TRUST_PROXY") == "1"))
    print(f"door: listening on {port}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
