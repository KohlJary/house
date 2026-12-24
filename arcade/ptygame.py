# SPDX-License-Identifier: MIT
"""A terminal game in a pseudo-terminal, its screen read by pyte (a terminal emulator).

The same runner as the vessel's term_game/pty.py, plus a window size on the pty: a
`docker run -t` client takes its size from its own terminal, and a pty starts at 0x0.
"""
from __future__ import annotations

import fcntl
import os
import pty as _pty
import select
import signal
import struct
import termios
import time
from typing import Dict, List, Optional, Sequence, Tuple

import pyte

# Variables a game reads that must not leak in from the service's own environment.
# An empty NETHACKOPTIONS stops NetHack 3.6.7 at an error screen (checked 2026-12-24).
SCRUB = ("NETHACKOPTIONS", "HACKDIR", "NETHACKDIR", "CRAWL_DIR", "CRAWL_NAME", "CRAWL_RC", "DISPLAY")


class PtyGame:
    def __init__(self, argv: Sequence[str], *, env: Optional[Dict[str, str]] = None,
                 cwd: Optional[str] = None, cols: int = 80, rows: int = 24):
        self.cols, self.rows = cols, rows
        self._screen = pyte.Screen(cols, rows)
        self._stream = pyte.ByteStream(self._screen)
        base = {k: v for k, v in os.environ.items() if k not in SCRUB}
        base.update({"TERM": "xterm", "COLUMNS": str(cols), "LINES": str(rows)})
        base.update(env or {})
        pid, fd = _pty.fork()
        if pid == 0:  # the child: become the game
            try:
                fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
                if cwd:
                    os.chdir(cwd)
                os.execvpe(argv[0], list(argv), base)
            finally:
                os._exit(127)
        self.pid, self.fd = pid, fd
        self.exit_status: Optional[int] = None
        try:
            fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        except OSError:
            pass

    def pump(self, timeout: float = 0.5, settle: float = 0.15) -> bool:
        """Read output until it has been quiet for `settle` seconds (or `timeout` passes).
        Returns False once the game has gone away."""
        end = time.monotonic() + timeout
        quiet_since = time.monotonic()
        poller = select.poll()
        poller.register(self.fd, select.POLLIN | select.POLLHUP)
        while time.monotonic() < end:
            if poller.poll(50):
                try:
                    data = os.read(self.fd, 65536)
                except OSError:
                    data = b""
                if not data:
                    self._reap()
                    return False
                self._stream.feed(data)
                quiet_since = time.monotonic()
            elif time.monotonic() - quiet_since >= settle:
                break
        return self.alive

    def write(self, data: bytes) -> None:
        if self.alive:
            try:
                os.write(self.fd, data)
            except OSError:
                self._reap()

    def screen(self) -> Tuple[List[str], Tuple[int, int]]:
        return ([line.rstrip() for line in self._screen.display],
                (self._screen.cursor.x, self._screen.cursor.y))

    @property
    def alive(self) -> bool:
        if self.exit_status is not None:
            return False
        try:
            pid, status = os.waitpid(self.pid, os.WNOHANG)
        except ChildProcessError:
            self.exit_status = -1
            return False
        if pid:
            self.exit_status = status
            return False
        return True

    def wait(self, seconds: float) -> bool:
        """Read until the game exits or `seconds` pass. True if it exited."""
        end = time.monotonic() + seconds
        while time.monotonic() < end and self.alive:
            self.pump(0.2, 0.05)
        return not self.alive

    def _reap(self) -> None:
        if self.exit_status is None:
            try:
                _, self.exit_status = os.waitpid(self.pid, 0)
            except ChildProcessError:
                self.exit_status = -1

    def close(self, grace: float = 3.0) -> None:
        """SIGHUP first (NetHack and DCSS save on hangup), then SIGKILL."""
        if self.alive:
            try:
                os.kill(self.pid, signal.SIGHUP)
                if not self.wait(grace) and self.alive:
                    os.kill(self.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            self._reap()
        try:
            os.close(self.fd)
        except OSError:
            pass
