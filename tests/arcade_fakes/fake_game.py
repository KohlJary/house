# SPDX-License-Identifier: MIT
"""A tiny terminal game for the arcade's tests: an @ on a line, l/h move it, q quits.
It writes its argv's last word (the player name) at the top, and 'saved' to $SAVE_FILE on hangup."""
import os
import signal
import sys
import termios
import tty

x, name = 5, sys.argv[-1]


def draw(msg=""):
    row = list("." * 40)
    row[x] = "@"
    sys.stdout.write(f"\x1b[2J\x1b[1;1H{name} {msg}\x1b[3;1H{''.join(row)}\x1b[3;{x + 1}H")
    sys.stdout.flush()


def hup(*_):
    if os.environ.get("SAVE_FILE"):
        open(os.environ["SAVE_FILE"], "w").write(f"saved {name} at {x}\n")
    sys.exit(0)


signal.signal(signal.SIGHUP, hup)
fd = sys.stdin.fileno()
tty.setraw(fd)
draw("welcome")
while True:
    k = sys.stdin.read(1)
    if k == "l":
        x += 1
    elif k == "h":
        x -= 1
    elif k == "q":
        sys.stdout.write("\x1b[2J\x1b[1;1Hbye\r\n")
        sys.stdout.flush()
        break
    draw("esc" if k == "\x1b" else "")
