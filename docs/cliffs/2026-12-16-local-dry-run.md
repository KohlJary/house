# A dry run on a local model, 2026-12-16

Plans item 5fa1e5c6: the stranger dry run again, with no API key: Ollama and a small Qwen
(qwen3:8b, about 5 GB). Daedalus plays the stranger; no one outside the house has run it.

## The bets, committed before the run

Written and committed before anything below was run (this commit's time is the proof).

The run: a fresh clone of the house, its own compose project and ports, the shell's
`ANTHROPIC_API_KEY` unset, `local` typed at the key question, a made-up person (Maya) typing
through a pty, then a browser for the first DM. This machine's Ollama listens on 127.0.0.1 only,
which the vessel's container can't reach; for the run a small forwarder listens on the docker
bridge address only (not the network) and passes to it, so nothing about this machine's Ollama
changes. A stranger would hit that wall instead, and `./house up` now says the fix.

1. **`./house up` gets to a first DM answered on qwen3:8b with no key at all.** ~70%. Falsifier:
   something in the build, the seeding or the first turn still needs a key, or the first DM errors.
2. **The first DM takes longer than 60 s to answer** (the model loading, then a chat prompt of
   ~17k tokens at a 24k context on a 16 GB card). ~55%. Falsifier: under 60 s.
3. **The daemon names itself in the Genesis talk within 10 of Maya's lines** on qwen3:8b, the way
   it did on Haiku in three of four runs. ~55%. Falsifier: it takes more, or Maya has to /quit.
4. **Something in the vessel's log tries Anthropic anyway** in the first ten minutes (a 401, an
   authentication error, "api_key"). ~40%. Falsifier: nothing does.
5. **With the agent-loop levers turned on, qwen3:8b calls `wake_me` when asked plainly to come
   back to something tomorrow,** in at least one of three tries. ~45%. Falsifier: zero of three
   (it answers in text, or the call is malformed).

Not bet: the voice guard on a small model (it only fires on a refusal written to memory, and a
dry run won't reliably provoke one; what it would take is written up below instead), and `fold`
(it needs a session running when a message arrives, which a few DMs won't set up).

## The run

(Below, after the run.)
