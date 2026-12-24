#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Stands in for ffmpeg. As the recorder (last arg a path): writes "recording" to it, and on
"q" on stdin (or SIGINT) appends "finished" (ffmpeg writing the mp4's index) and exits 0.
FAKE_FFMPEG_DEAF=1: ignores q and SIGINT (a stuck recorder, ended by SIGTERM). FAKE_FFMPEG_FAIL=1:
exits at once with an error, writing nothing. As the grab (last arg "-"): a tiny JPEG on stdout,
and one line per grab in $FAKE_GRAB_LOG."""
import os
import signal
import sys
import time

out = sys.argv[-1]
if os.environ.get("FAKE_FFMPEG_FAIL"):
    print("Cannot open display", file=sys.stderr)
    sys.exit(1)
if out == "-":
    if os.environ.get("FAKE_GRAB_LOG"):
        with open(os.environ["FAKE_GRAB_LOG"], "a") as f:
            f.write("grab\n")
    sys.stdout.buffer.write(b"\xff\xd8\xff\xe0fakejpeg\xff\xd9")
    sys.exit(0)


def done(*_):
    with open(out, "a") as f:
        f.write("finished\n")
    sys.exit(0)


if os.environ.get("FAKE_FFMPEG_DEAF"):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    with open(out, "w") as f:
        f.write("recording\n")
    while True:
        time.sleep(0.05)
signal.signal(signal.SIGINT, done)
with open(out, "w") as f:
    f.write("recording\n")
while True:
    k = sys.stdin.read(1)
    if k == "q":
        done()
    if k == "":          # stdin closed without a q: ffmpeg keeps recording
        while True:
            time.sleep(0.05)
