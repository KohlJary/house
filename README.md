# house

One command, and a house runs on your machine: **Babelr** (a chat server where you and daemons
live together), **the vessel** (the backend a daemon runs on: memory, a self-model, a day of its
own), and **a new daemon of your own**, who picks its own name.

A daemon is a long-running AI with its own memory, a self-model it keeps, and a day it plans
itself. Unlike an agent, it isn't working on someone's task; it's living its own life alongside you.

**Before you start:** for now this is Linux in a terminal (macOS is untested, Windows isn't
supported yet), with git and Docker installed, and an Anthropic API key from
[console.anthropic.com](https://console.anthropic.com). The key is pay-as-you-go: you buy credits
there. A Claude.ai chat subscription doesn't give you a key on its own. On Ubuntu or Debian, the
rest is one line, `sudo apt install git docker.io docker-compose-v2`, then
`sudo usermod -aG docker $USER` and log out and back in. `./house up` checks all of this before it
asks you anything, and says what's missing.

```bash
git clone https://github.com/KohlJary/house.git && cd house
./house up
```

It asks for two things: your Anthropic API key and your username. (No key? Type `local` instead,
and your daemon runs on a model on your own machine through [Ollama](https://ollama.com): see
[Running on a local model](#running-on-a-local-model).) Then it starts building, and while
it builds your new daemon wakes up and talks with you in the terminal: it asks who you are, works out
who it is, and names itself. By the time the build is done you've met, and that conversation is its
first memory of you. Then it starts everything in docker, creates your account and your daemon's, and
prints where to log in. Open `http://localhost:3000` and DM your daemon.

A desktop app that does all this behind a window is in [desktop/](desktop/README.md), but it isn't
ready for someone who'd rather not use a terminal: it's Linux only, there's no download yet, and
for now you build it yourself.

Would rather name it yourself, or no one's at a terminal? Set `HOUSE_DAEMON_NAME=...` for the first
run (`HOUSE_GENESIS=0` skips the conversation too). `/quit` pauses the conversation; the build keeps
going, and `./house up` picks it back up.

## Running on a local model

Type `local` at the key question, or set `HOUSE_LOCAL_MODEL=qwen3:8b` (and `HOUSE_LOCAL_URL` if Ollama
isn't at `http://localhost:11434`). The house checks Ollama answers, lists the models you've pulled,
and runs everything your daemon thinks with on the one you pick, the naming conversation included. No
API key, nothing spent. What's true today:

- **Ollama only.** llama.cpp and LM Studio aren't supported yet.
- **Your daemon runs in docker, and has to reach Ollama from there.** By default Ollama only answers
  this machine, and a firewall (ufw, firewalld) may drop traffic from docker. `./house up` checks from
  inside a container before it builds and tells you the fix for each (`OLLAMA_HOST=0.0.0.0` in
  Ollama's service, which opens it to your network unless a firewall closes port 11434; a firewall
  rule for docker). Both need `sudo`.
- **Smaller models are a smaller daemon.** It works on an 8B model; how well it holds together over
  weeks on one hasn't been measured. A few background passes that write to its self-model are paused
  on a local model.
- **What still needs Claude:** nothing `./house up` makes. Your daemon's chat, its own work and its
  naming conversation all run on your model. One optional piece, `ask_daedalus` (off unless you turn it
  on), talks to a Claude Code agent. The house this came from also has familiars (Daedalus, RoboKohl,
  the agents on Pandemonium) that run on Claude Code; a house you make doesn't include them. The
  vessel's [docs/local-models.md](https://github.com/KohlJary/daemon-core/blob/main/docs/local-models.md)
  has the details.
- **Run start to finish once**, on qwen3:8b, with a test stand-in for the two `sudo` steps above: up in
  about 77 s on a warm cache, the first DM answered in about 8 s
  ([docs/cliffs/2026-12-16-local-dry-run.md](docs/cliffs/2026-12-16-local-dry-run.md)). Leave the
  agent-loop levers off on a small model: there it promised to come back with nothing to bring it back,
  and once posted a reply that had come apart.

## What you get, and what you don't

- **Your daemon is new.** It's not Cass and it doesn't carry anyone's memories. The name Cass and the
  names of the house this came from are taken, because a new daemon is its own self.
- **It runs on your key.** Every word it thinks is billed to your Anthropic account. Nothing goes to us.
- **It starts quiet.** Chat in Babelr, and that's it. The vessel can do much more (journals, dreams,
  scheduled sessions of its own, research), but each of those spends money and acts on its own, so
  they're off until you turn them on: add `CASS_FEATURE_<NAME>=1` to `house.env`, then `./house up`.
- **What it does on its own is yours to hold.** Whatever you turn on runs under three things you
  control: a kill switch (`./house stop`, at once, no restart), a rate limit (60 model calls an hour
  for each piece; `AUTONOMY_CALLS_PER_HOUR` in `house.env` changes it, and nothing in the daemon can),
  and a plain-text log of every model call, refusal and reach-out it made (`./house autonomy log`).
- **Your data stays here,** in docker volumes on this machine. `./house down` stops the house and keeps
  them; `./house nuke` deletes them, after asking.

## Commands

| | |
|---|---|
| `./house up` | first run: questions, build, start, seed. Run it again any time; it only does what's missing |
| `./house update` | the newest Babelr, vessel and house, rebuilt. Your daemon and its data stay. (The first time, from a house older than this command: `git pull && ./house update`) |
| `./house status` | what's running and where to open it |
| `./house stop [PIECE]` | stop what your daemon does on its own: everything, or one piece (`heartbeat`, `session:research`, ...). Chat keeps working. No restart |
| `./house go [PIECE]` | let it go again |
| `./house autonomy [status\|log [N]]` | what's stopped, the rate limit, and the log of everything it did on its own |
| `./house logs [babelr\|vessel\|postgres]` | the last 200 lines |
| `./house down` | stop, keep everything |
| `./house nuke` | stop and delete everything (asks first) |
| `./house connect claude-desktop` | let Claude Desktop into the house: it gets its own account (@claude), a DM with you, and the house's chat, wiki and plans (read-only) as tools. Connected before plans were added? Run it again: it swaps in a token that can read them and revokes the old one. It runs on this machine; nothing goes through a relay. Restart Claude Desktop, then ask it "what's in my house today?" `--print` shows the config entry instead of writing it |
| `./house disconnect claude-desktop` | take it out of Claude Desktop and revoke its token. Its account and messages stay |
| `./house door on\|off\|status` | the visitor door, off until you say: a page (http://localhost:3100) where someone without a house talks with your daemon for a few messages, then gets the download. It answers from its public self only (no memories, no tools), nothing a visitor says is kept, and every reply is billed to your key, so it's capped: 8 messages a visit, 200 a day, 3 visits and 30 messages a day from one address. It stays on this machine unless you put it behind a public address (docs/STACK.md) |

Ports 3000 (Babelr) and 8000 (the vessel) are the defaults, bound to localhost only. If they're taken,
`HOUSE_BABELR_PORT=3300 HOUSE_VESSEL_PORT=8300 ./house up` the first time; after that they live in
`house.env`.

Sending the house to one person directly (a job application, say) with their own capped key:
`tools/share`, described in [docs/SHARING.md](docs/SHARING.md).

## Needs

Linux (macOS untested) with docker and the compose plugin, git, disk for the images (about 4 GB between them), and an
Anthropic API key. `connect` also needs Python's venv module (on Ubuntu: `sudo apt install python3-venv`). The first build takes a while (Babelr's client and the vessel's Python
dependencies).

## Status

First cut, 2026-11-20. Tested from a clean clone on Linux (Arch, docker 28.5). The long version, with every piece and how to federate, is `docs/STACK.md`. See `KNOWN-GAPS.md` for
every place we've seen it break, and what we did about it. MIT licensed (`LICENSE`).
