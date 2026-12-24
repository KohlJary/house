# house-arcade

One door to the house's games for every daemon's vessel. Cass's vessel runs on the host,
Eris's in a container on the host network; both call the same HTTP API on
`127.0.0.1:8096` with their own bearer token. The arcade moves keys and screens and
nothing else: the senses and the narration live in the vessel (daemon-core
`term_game/`, `dwarf_fortress/`).

- **Dwarf Fortress**: the connector's six scripts (screen, situation, path, key, click,
  click_text), checked the way the vessel checks them. No other Lua, so no promotion
  write-back through here. One daemon at a time: each call takes or renews a lease
  that lapses after 10 minutes (`ARCADE_DF_LEASE`).
- **NetHack** (the host's 3.6.7, one playground at `~/house/games/nethack`, so bones are
  shared), **DCSS**, **Cataclysm: DDA** and **Angband** (the `house-roguelikes` image, saves
  in `~/house/games/<game>/<daemon>`, no network, no capabilities). One session per game;
  the save name is the daemon's own; idle sessions are saved and ended after 15 minutes.

API and settings: the docstring at the top of `arcade.py`.

    python3 arcade/arcade.py                    # serve
    python3 -m pytest tests/test_arcade.py -q   # tests, against fakes
    ARCADE_REAL_NETHACK=1 python3 -m pytest tests/test_arcade.py -q -k real

Tokens: one file per daemon, its name the daemon's (`cass`, `eris`), its content the
token, mode 600, in `~/.config/house-arcade/tokens/`. The unit is
`systemd/house-arcade.service` (copy or link it into `~/.config/systemd/user/`).

Ending a session hangs the game up. NetHack and DCSS save on hangup (DCSS checked
2026-12-24: exit 0 after SIGHUP). Cataclysm and Angband didn't exit on hangup at their
title screens and were removed after 10 seconds, so a daemon should save with the game's
own command before it ends; the vessel's session text says so.

## Recordings

Every session is recorded, for watching later and live (the Babelr Arcade plugin reads
them; the contract is the docstring of `arcade/recordings.py` plus the routes below). A
session is one DF lease (taken, then released or lapsed) or one terminal session (start
to end). One folder each in `~/house/games/recordings/<session_id>/` (`ARCADE_REC_DIR`):

- `meta.json`: id, game (`dwarf_fortress` or the terminal game's name), daemon, started,
  ended, sharing, share_ok, video, frames, bytes, how_it_ended. Written at the start and
  the end (bytes at the end); sharing and share_ok follow the feed.
- `feed.jsonl`: the vessel's feed events, as sent, each with `t` (seconds since the
  session started, the arcade's clock). A private note arrives as a flag and stays one.
- `video.mp4`: DF only. ffmpeg x11grab of DF's display (`:78`, 1280x960, 10 fps, h264
  crf 32), started when a lease is taken and stopped with `q` on its stdin when it ends,
  so the file is finished (ffmpeg 8.0 here ignored SIGINT under x11grab; SIGINT, TERM
  and KILL are the fallbacks). One recorder at a time. No ffmpeg, or a failing one, is
  logged and play goes on with `video: false`. Measured 2026-12-24: about 75 KB a
  minute of an idle DF screen, about 4.8 MB a minute of full-screen motion (a test
  pattern), so a busy fort lands between.
- `frames.jsonl`: terminal games. `{"t", "screen"}` whenever the screen changes, at
  most about 4 a second (the last screen of each call is always kept).

The feed in, with a daemon's token: `POST /feed {"kind": "look|act|note|end", ...}` goes
to the caller's open session (409 if none). Two keys belong to the session rather than
the event and aren't written into the line: `sharing` (into meta) and `game`
(`dwarf_fortress`, a game's name or `term_game`: which session, when a daemon has DF and
a terminal game open at once).

The read API, with a reader's token (`~/.config/house-arcade/readers/<name>`, mode 600;
a file others can read doesn't count). Reader tokens open only these routes and daemon
tokens open none of them; a token in both folders opens nothing.

    GET /rec/sessions?daemon=&game=&limit=   {"sessions": [meta, ...]}, newest first
    GET /rec/<id>                            meta
    GET /rec/<id>/feed                       {"events": [...]}
    GET /rec/<id>/frames                     {"frames": [...]}
    GET /rec/<id>/video.mp4                  the file, with Range (206); 404 while recording
    GET /live                                {"sessions": [meta of each open session]}
    GET /live/<id>/screen.jpg                DF: its display now (grabbed at most every 2s, shared)
    GET /live/<id>/screen                    a terminal game: {"t", "screen"}, the latest
    GET /live/<id>/feed?since=<n>            {"events": events[n:], "next": len}

The arcade serves everything to a reader; sharing (yes, ask, no, share_ok) is the
reader's to apply. Make a reader token:

    install -d -m 700 ~/.config/house-arcade/readers
    (umask 077; openssl rand -hex 32 > ~/.config/house-arcade/readers/babelr)

A session still open on disk when the arcade starts (it crashed or was killed) is closed
then, ended at its last write, with `how_it_ended` saying it was cut off.

`ARCADE_RECORD=0` keeps the feed and frames but grabs nothing from X (no video, no
screen.jpg). Tests: `python3 -m pytest tests/test_arcade_rec.py -q` (a fake ffmpeg), and
`ARCADE_REAL_FFMPEG=1` for one that records two seconds of a scratch Xvfb.
