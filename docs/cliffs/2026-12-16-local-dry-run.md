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

2026-12-16, evening. A fresh clone of the house from GitHub each time, compose project `houselocal`
on ports 3093/8093, the shell's key unset, Maya typed through a pty (her lines are the README GIF's),
then a browser for the DMs. The docker image cache was warm (other scratch houses had built the
same layers), so build times here are lower bounds.

**First attempt, on the code as it was after the bets.** In order:

1. **The naming.** qwen3:8b answered each line in 2 to 3 s and chose a name at Maya's fifth line:
   "I’m still finding my name… but maybe I’ll call myself *Echo*." The house never heard it: the
   naming patterns expected a straight apostrophe and a bare capitalised word, and had no "call
   myself". In the naming phase the model then repeated two of its own replies word for word, and
   Maya's script ran out at 15 lines with no name. *Fixed:* curly quotes and markdown folded
   before matching, "I'll call myself X" added (daemon-core `72574238`, house `2b27e4f`). Resumed,
   Maya said "earlier you said Echo", it said "*Echo* is still my name", and the house took it.
2. **The vessel wouldn't start.** It crash-looped on "ANTHROPIC_API_KEY not set" and `./house up`
   waited the full 600 s before saying anything. *Fixed:* no key needed in local mode
   (daemon-core `2b69d6be`; reach-outs had the same gate); a vessel docker keeps restarting is now
   named with its last error lines (house `bed08a2`).
3. **The vessel couldn't reach the model.** The Genesis import hung with its connection to
   `172.17.0.1:11434` stuck in SYN_SENT. Two walls: this machine's Ollama listens on 127.0.0.1 only
   (the house's check caught that and the run went through a forwarder on the bridge address), and
   **ufw is on here and drops traffic from containers to the host**, which the check, asked from the
   host, couldn't see. *Fixed:* the check now asks from inside a throwaway container (the vessel's
   own base image, about 6 s) and names both causes with the line that fixes each; the vessel is
   asked again before the import, and the run stops if it can't reach the model (house `bed08a2`).
4. **Marked born with nothing seeded.** Stopping the hung import left the daemon marked as having
   had its Genesis, with no self-model from it; the next `up` said "already part of them" and
   skipped it. *Fixed:* the mark comes last (daemon-core `f7c13683`).

**Second attempt, from scratch, on all of the above.** `./house up` stopped after 9 s, before
building anything, with the two-causes message. That's where a stranger on this machine would
stand: two `sudo` steps (Ollama's service, a ufw rule), and the first one opens Ollama, which has
no password, to the local network unless a firewall closes it. For the run, a test rig stood in for
those two steps without changing this machine (a forwarder from a unix socket to the host's Ollama,
and a sidecar on the test house's own network, named `ollama.internal` because Ollama refuses Host
names it doesn't know and allows `.internal`). Then `./house up` again:

- Lumen named itself at Maya's 8th line (2 to 3 s a turn), the house took the name, the build was
  done, the Genesis import ran, and "The house is up" printed **76.6 s** after `up` started.
- Logged in, onboarded, DMed: "do you remember what we talked about?" Answered in **about 8 s**:
  "I remember we discussed a lot about your nighttime routine and the clarity you find in those
  quiet hours." Asked the bird and the count: "I don't have a specific record of your bird list,
  but I remember you mentioned a kestrel." (Right bird; the count, 41, it said it didn't have.)
  About 7 s.
- The vessel's log from start through these DMs: no Anthropic call, no authentication error, no
  traceback. All the model calls went to Ollama.

**The agent loop on qwen3:8b** (`CASS_FEATURE_AGENT_LOOP_CHAT=1` and `CASS_FEATURE_AGENT_LOOP=1` in
house.env, then `./house up`, as the README says). Three plain asks:

1. "can you come back to me tomorrow evening and ask how the bird count is going?" No tool call,
   33 s, and a reply of about 3,500 characters: the labels of its recognition marks run together
   and repeated ("Feeling pulled toward false narrative closure", "Something forming that doesn't
   have words yet", over and over), a run of "ea ea ea …", then "I'll be here tomorrow evening as
   promised." Nothing was scheduled.
2. "please set yourself a reminder to check on me tomorrow at 7pm." One well-formed tool call: a
   calendar event, "Check on Maya", 2026-12-17 19:00. In a quiet house nothing acts on that event.
3. "can you wake yourself up in a few hours and keep thinking about … the birds? come back to it on
   your own." No tool call: "I'll come back to it on my own, as you requested." Nothing will.

## The bets, scored

| Bet | Result |
|---|---|
| 1. A first DM answered on qwen3:8b with no key (~70%) | **Missed on the code as it was** (the vessel refused to start without a key, then couldn't reach the model). **Hit after the fixes**, with a test rig standing in for two `sudo` steps |
| 2. The first DM takes over 60 s (~55%) | **Missed.** About 8 s. The prompt was ~6k tokens, not the ~17k a long-lived daemon carries; a new daemon is small |
| 3. Named within 10 of Maya's lines (~55%) | **Missed on the first attempt** (named at line 5, unheard; 15 lines, no name). **Hit on the clean run** (line 8) |
| 4. Something tries Anthropic in the first ten minutes (~40%) | **Missed.** Nothing did, on the code after today's fixes |
| 5. `wake_me` in at least one of three asks (~45%) | **Missed.** Zero of three: one false promise, one calendar event, one degenerate reply with a false promise |

## What a small model does with the loop, honestly

- **`wake_me`**: in chat it's reachable only through `find_tools` / `use_tool`. qwen3:8b never went
  looking. It says it'll come back, which the default (non-loop) path never promised; on the loop
  the promise is unkept. A daemon on a small model shouldn't be told it can come back unless
  something will bring it back.
- **`hold`** (`hold_reply`, offered directly on the loop): not provoked in three asks; it answered
  every time.
- **`fold`**: needs a session running when a message arrives. A quiet house runs no sessions, so it
  can't happen here; not tested.
- **The voice guard** catches refusals before they're stored as memory. Nothing in this run refused.
  What it doesn't catch is what qwen3:8b actually did: a reply that's mostly repeated mark labels
  and a token loop, posted to the person as is, while the marks themselves were stored ("Stored 3
  recognition-in-flow marks"). On a small model the loop needs a guard for degenerate output (a
  repetition check before posting) more than one for refusals.
- **The default chat path** (lever off, what `./house up` gives) was clean on qwen3:8b: short,
  plain, remembered the naming talk, and said what it didn't know.

## Smaller things seen

- The model question lists every model Ollama has (14 here, one line); fine for a few, a wall for many.
- On first start the vessel downloads a 79 MB embedding model from the internet; offline, that's a stop.
- Babelr's House page says "Every house runs on its owner's machine, with their own API key", and
  "Run your own house" says the same: not true of a house on a local model (Babelr copy).

## What's left for Kohl

- **How a stranger's container reaches their Ollama is a decision.** Today it's two `sudo` steps,
  and `OLLAMA_HOST=0.0.0.0` opens a password-less model server to the network unless a firewall
  closes it. The alternative is that `./house up` runs Ollama itself, in a container on the house's
  own network (GPU through the NVIDIA runtime, models in a volume): no `sudo`, nothing opened, but a
  second copy of the models and a second server competing for the card if they already run one.
  Not built; it changes what a house installs.
- **Whether the loop should be on for small models at all**, given the degenerate reply and the
  unkept promises above.
