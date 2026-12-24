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
