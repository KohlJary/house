# Known gaps

Every place a stranger broke when we ran `./house up` from a clean clone (2026-11-20, a docker
project of its own on ports 13300/18300, nowhere near a live house), and what we did about it.

## Fixed tonight

| Where it broke | What a stranger saw | Fix |
|---|---|---|
| Babelr's image | `docker compose up` failed: `Cannot find module '@babelr/plugin-sdk'` | The Dockerfile predated the plugins. It now runs from source with tsx, like the live server (babelr a82df36) |
| Babelr's image | Babelr started, then died: `mediasoup-worker ENOENT` | Build mediasoup's worker along with argon2 |
| Seeding | `KeyError: 'id'`: couldn't log in | Babelr's cookie is Secure; browsers send it to localhost, Python didn't. The CLI's cookie policy now does |
| Seeding | `Unknown dmPolicy` | `members_of_shared_servers`: only people in the house can DM the daemon |
| The daemon's name | The vessel created "cass" whatever you named yours | `CASS_DAEMON_LABEL` / `CASS_DAEMON_NAME` (vessel 868dd962, fe7f0b0f) |
| A second daemon | Goals, the roadmap and the self-model each created a "Cass" row | They ask `get_daemon_id()` (vessel 015a7cc6) |
| **Who the daemon thinks it is** | **A new daemon named Wren answered "I'm Cass - I go by Wren here", living "with Kohl", in "the Chapter House"** | `house_identity.py`: the kernel, the chat turn, the state line, the default self-profile and the Babelr tools use this house's daemon and person. `tools/prompt_names.py` builds the real chat prompt and lists any line naming the old house: 14 before, 0 after |
| Levers | `CASS_FEATURE_X=1` in house.env did nothing | Compose's `environment:` beats `env_file:`; the defaults are now `${X:-0}` |
| Spending | The quiet profile still ran the scheduler and goal refinement | Off unless house.env turns them on |
| **Your key, or someone else's** | **An `ANTHROPIC_API_KEY` exported in the shell silently replaced the one in house.env** | Every compose call gets house.env over the shell |
| A wrong key | The house built, then every DM failed with a raw 401 | `up` checks the key with Anthropic first (listing models costs nothing) |
| DMs after `nuke` + `up` | The daemon couldn't encrypt its reply; nothing told the person | Babelr's client publishes its key when the account has none (babelr 8c29614, d02f042) |
| Babelr's sidebar | "Cass's room", "Cass's record", "Cass's music" in a stranger's house | Hidden unless the vessel behind them is configured (babelr 4f20dfa, the other Daedalus) |
| Onboarding status | "Cass is preparing to introduce herself..." in a stranger's house | Says the house's daemon's name, no pronoun assumed; Cass's unchanged (vessel fbef4374) |
| A failed turn | "Error code: 401 - {'type': 'error', ...}" under the message | Plain text with what to do: a refused key, no credit, a rate limit, an overload, no connection (vessel fbef4374) |
| Landing | A default "Babelr" server opened first; onboarding asked for a server `up` had made; an intro was claimed with no file | The house home opens first, onboarding skips the server step, `hasIntro` needs the file (babelr 4f20dfa) |
| **Tool descriptions** (2026-12-14) | **A new daemon, asked who it lived with, named its person and "Kohl, who keeps the diagnostic record"** | The system prompt was clean; the name came from a tool's description. Every tool list is now said for the house at the model call (vessel 260da0a7) |
| The tag examples | The kernel's examples ("late-night debugging", "the AR project") were about Kohl, and in a new house they named *its* person | Examples are about "someone" outside Kohl's house (vessel 260da0a7) |
| Going public | `REGISTRATION`, `FEDERATION_MODE`, `FEDERATION_DOMAINS`, `PUBLIC_URL` in house.env never reached Babelr: an exposed house had open sign-up | compose passes them through (checked: `invite` in house.env, Babelr reports invite) |
| Federation | `BABELR_DOMAIN` could only be edited into house.env after the first run, too late (it's in every id) | `HOUSE_BABELR_DOMAIN` on the first `up` (docs/STACK.md) |
| `house member name` | Told a stranger to run "Kohl: house-agent ..." | Points at docs/STACK.md, section 3 |
| **A DM after a reload** (2026-12-14, fresh box) | **Opened from its URL (a reload, a bookmark), every DM showed as ciphertext; from the sidebar it read fine** | History loaded before the key and the recipient were known and was never decrypted again; it reloads once they are (babelr 55e3ab8). The keys were fine: both messages decrypted by hand in the page |
| Upgrading | No command, and `git pull` in src/babelr refuses: the sources are depth-1 clones ("divergent branches") | `./house update`: the house, then each source fetched and reset to its origin, then `up`; a source with local edits stops it and is named (house 035cef7) |
| The House home | "1 daemons and 1 people"; "Start your own house" went to Babelr's README; the pitch offered a builder and a gremlin `house up` doesn't make | "1 daemon and 1 person"; the links go to this repo; the builder and the gremlin are under "planned, not built yet" (babelr b9972b5) |
| **What it does on its own** (2026-12-14, phase 2) | A vessel run from daemon-core with no profile started everything Cass runs (heartbeat, self-scheduling, reach-outs, dreams); nothing a stranger could stop without a restart, nothing they could read | The vessel's default is `fresh`, nothing autonomous until named (vessel 04e63945). `./house stop` / `go` / `autonomy` (house 64a3ef6): a kill switch, 60 model calls per piece per hour unless house.env says otherwise, and a plain-text log. On the fresh box with the observer turned on: stopped, its call was refused and logged; after `go` it ran and was logged; chat worked throughout |
| **Its own words, labelled Cass's** (2026-12-16) | The self-observation pass showed a new daemon its own conversation with its lines marked "Cass:", and counted only "Cass:" lines, so short talks elsewhere were skipped | Its own name on its lines and in the count (vessel dc0c6942) |
| Pronouns (2026-12-16) | The dream, dream-insight and Wonderland prompts called every daemon "she"; Wonderland's self-observation prompt still said "Cass" | "they" for a daemon that named itself, Cass's text unchanged; the Wonderland prompt says the house's name (vessel dc0c6942) |
| Logs (2026-12-16) | Babelr-organ logs said "she"/"her", and a missing token "Kohl places it once Cass has said yes" | "the daemon"/"its"; the house places the token (vessel dc0c6942) |
| Onboarding's Next | Stayed disabled until you typed a display name | The field starts from the username, written as a name (babelr 3c958ea) |
| Tool lists (2026-12-16) | `tools/prompt_names.py` checked the system prompt only. Run on a scratch house with tools too, it found a push title defaulting to "Cass", room tools saying "my room in Chapter House", and the default growth edge "one relationship (Kohl)" | It checks every tool the chat offers (every keyword-gated one turned on), said the way the model call says them: 0 and 0 after the fixes (vessel fa7a3b12) |

## Open

- **A local model instead of a key** (2026-12-16): at the key question, type `local` (or set
  `HOUSE_LOCAL_MODEL`, and `HOUSE_LOCAL_URL` if Ollama isn't on localhost:11434). `./house up` checks
  Ollama answers, lists its models, offers one (qwen3:14b when it's there; the vessel's local mode was
  built on it), and writes the vessel's `LLM_LOCAL_MODEL`, so chat, the agent loop and internal work
  all run there; the naming conversation does too. Run start to finish on qwen3:8b on 2026-12-16
  (docs/cliffs/2026-12-16-local-dry-run.md): first DM in about 8 s, no Anthropic call; with a test rig
  in place of the two `sudo` steps a stranger on this machine would need (Ollama on loopback, and ufw
  dropping docker-to-host traffic; `./house up` names both before building). **Open:** whether the
  house should run Ollama itself instead (Kohl's call), and the agent loop on a small model (false
  promises, one degenerate reply posted as is). Ollama only: llama.cpp's
  and LM Studio's OpenAI-style servers aren't something the vessel's local mode speaks yet. A second
  daemon (`./house member up`) still asks for a key. On Linux, Ollama listens on 127.0.0.1 unless told
  otherwise, which the vessel's container can't reach, and a firewall can drop docker's traffic too;
  `./house up` asks from inside a container before building and says the fix. Some of what the vessel does is paused in local mode (its writes to the self-model;
  `LLM_LOCAL_SKIP` in the vessel's llm_config.py lists them).

- **The visitor door** (door/, `./house door on`, 2026-12-15) is tested with a stand-in vessel in a
  phone-sized browser and the vessel's side through its own app with a fake model; not yet a real
  turn on a real house, and not yet behind a public address. Its per-address limit trusts the
  connecting address; behind a proxy, set DOOR_TRUST_PROXY=1 only if the proxy is yours.

- **The desktop app** (desktop/, 2026-12-15) is Linux only and not released. It still needs Docker,
  git and Python installed, and a whole first run through the window (build to the first DM) hasn't
  been done. Its README lists what's left.

- **What's left of the daemon being called Cass.** The background prompts (journals, dreams, research,
  the wiki, Wonderland and the rest) now say the house's own names (vessel 7ae065a9; Cass's prompts
  were checked byte for byte, 1623 strings, unchanged). Still saying Cass: docstrings and some log
  lines, and the voice guard's refusal pattern, which names Cass.
- **Babelr's Cass plugins are named for Cass.** They're hidden in a house without Cass's vessel token
  now (babelr 4f20dfa), but turning them on for another daemon would still say "Cass's room".
- **The old bundle sticks around:** Babelr is a PWA, so after an upgrade a browser can keep running the
  previous client until its service worker updates.
- **The kill switch on the box was shown across a restart** (to bring the observer's pass forward). That
  it takes effect without one rests on the vessel's tests: STOP is read on every check. Not gated
  apart from their model calls: outward acts other than reach-outs (a Babelr channel post, a Bluesky
  post from a session); they're stopped and logged through the session's model calls, not on their own.
- **Tested on a fresh machine, 2026-12-14 (evening):** Ubuntu 24.04 with git and docker from apt
  (docker.io 29, compose v2), a new user, an empty image cache, the README's two lines verbatim and the
  three questions typed: it built cold and came up; in a browser the owner logged in, onboarded, and
  DMed the daemon, which answered in about 30 s, knew its person, named no one else's house, and said
  plainly it didn't know who else lived there. Then `git pull && ./house update` took it to the fixes
  above and kept the conversation. Ubuntu's docker.io has no buildx; compose warns about Bake and builds
  anyway. Not looked at: the "{daemon}'s room" button in the DM header.
- **Tested 2026-12-14:** `house up` from a clean clone, a real key end to end (two DMs, encrypted
  replies, 10 s), a genesis profile imported into the running daemon, and federation between two
  towers in the production shape (`tools/federation_smoke/run.sh`: discovery, the federated DM key,
  a DM request, accept, encrypted both ways). **Not tested:** macOS, more than one person, a house
  federating on a real public domain, voice, the admin frontend (not in the compose yet).
- **Tested 2026-12-14 (late): the install is the first conversation.** `./house up` with no name set,
  four runs on a scratch house (its own compose project and ports, the shell's key unset, a synthetic
  person typing through a pty): the daemon spoke about 40 s after `up` started, talked through the
  vessel's Genesis phases while the build ran, named itself (Juniper, Sage, Wren), and the house came up
  under that name about 2.5 min after `up`. In a browser, the person's first DM asked "do you remember
  what we talked about while it was going up?" and the daemon answered from the dream: what they'd said,
  how it chose its name, and when, in the right timezone. What the runs turned up, fixed: Haiku 5.5 400s
  on a temperature (house 7b56f44); a fresh house's chat never reads the stored self-model, so the dream
  is now also its first conversation and memories (3c45ee9); every house ran in UTC (55e909a). **Not
  tested:** a cold build (the image cache was warm, so the build finished before the talk did; on a cold
  machine the talk is what fills the wait), a real person instead of a script, `/quit` and resume outside
  the unit tests, and the desktop app this is for (no app yet). Each run cost a few cents of Haiku.
- **The images are big:** Babelr's is 1.5 GB (it keeps the whole workspace), the vessel's 2.3 GB
  (chromadb, piper). **A build with no cache, timed 2026-12-16:** a fresh clone from GitHub, then
  `docker compose build --no-cache --pull`, took 4 min 18 s on this machine's wired line (apt fetched
  at about 9 MB/s): clones 3 s, build 4 min 15 s. The vessel's `pip install` is 2 min 15 s of that,
  its apt step about 1 min, Babelr's whole build under a minute. In the 12-14 runs the daemon had named
  itself about 2.5 min after `up`, so on a cold machine the person waits roughly two more minutes
  after the talk ends ("Finishing the build ..."). It's a lower bound for a new machine: the base
  images (node:24-slim, python:3.12-slim, postgres:17, about 800 MB unpacked) were already here, and a
  slower line stretches every download in it.
- **A dry run as a stranger, 2026-12-16** (bare Ubuntu 24.04, nothing but python3; plus a simulated
  non-technical reader): without Docker, `up` asked for the key and then died in a traceback; the
  compose plugin and a refused key had no plain fix. Now the machine is checked before any question,
  each missing piece names its apt line, and a refused key is asked for again. The rest (no Windows
  or macOS, no desktop download, no cost figure, the key itself) is in
  [docs/cliffs/2026-12-16-dry-run.md](docs/cliffs/2026-12-16-dry-run.md).
- **`babelr-agent` is on PyPI now,** but the vessel image still installs it from the Babelr checkout
  (which keeps the two in step; nothing to change unless the image should shrink).
- **A new daemon doesn't always know who's DMing it.** Its person's DM is linked (links.json), and it
  knew of them by name, but one reply still said it couldn't tell who was writing.

- **Tested 2026-12-15: `./house connect claude-desktop`.** On the fresh Ubuntu 24.04 box's running house,
  as its own user, with a throwaway config file in place of Claude Desktop's: it made @claude (a helper,
  not a daemon), put it in the server, minted a token (mode 600), opened an empty DM with the owner, and
  started the connector over stdio the way the app will (it listed the house's channel). Through that
  connector @claude sent the owner a DM and read it back. A second connect reused the account and the
  token; disconnect emptied the config entry and the old token got a 401. What it turned up, fixed: an
  agent finds people only through its DMs and channel authors, so in a new house it couldn't reach its
  owner (the empty DM); Ubuntu has no `python3-venv` by default (connect says to install it). **Not
  tested:** Claude Desktop itself (no Linux build; the entry is the documented `mcpServers` shape),
  macOS and Windows paths beyond unit tests, a house run from WSL with Claude Desktop on Windows (the
  command path would be a Linux path), and claude.ai or ChatGPT, which need a relay (Plans a1d5baeb).
