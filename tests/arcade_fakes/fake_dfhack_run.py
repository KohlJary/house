#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Stands in for dfhack-run: logs each call's argv to $FAKE_DF_LOG and answers per script."""
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
with open(os.environ["FAKE_DF_LOG"], "a") as f:
    f.write(json.dumps(args) + "\n")
script = Path(args[2]).stem if len(args) > 2 and args[:2] == ["lua", "-f"] else None
if os.environ.get("FAKE_DF_DOWN"):
    print("DFHack is not running", file=sys.stderr)
    sys.exit(1)
if script == "screen":
    print("FOCUS dungeonmode/Default\n 0 the screen")
elif script == "situation":
    print('{"me": {"name": "Urist"}}')
else:
    print(" ".join(args[3:]) or "OK")
