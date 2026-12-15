# House, the desktop app

Everything `./house up` does, behind a window. Early: it runs on Linux, packaged as one AppImage.
There's no macOS or Windows build yet, and no release you can download.

What it does:

- **Checks what's missing first,** in plain words with where to get it: Python 3, git, Docker.
  The house still needs all three; the app doesn't install them for you.
- **Fetches the house** into its own folder (`~/.config/House/house` on Linux) the first time.
- **Runs `./house up` with the window as its terminal.** It asks for your API key (as a password
  field) and your username. Then, while docker builds, the Genesis talk happens in the window: your
  new daemon wakes up, talks with you, and names itself. The build log is folded away underneath.
- **A first run picks free ports itself,** and a key Anthropic refuses is forgotten, so **Try again**
  asks for it fresh. Nobody has to edit `house.env`.
- **Opens Babelr in the window, logged in as you,** when the house is up. Opening the app again
  goes straight in if the house is running, and brings it back up if it isn't.
- **The House menu** has the rest: stop what your daemon does on its own and let it go again, its
  log, connect Claude Desktop, update, shut down, and **Remove the house**, which first lists exactly
  what it deletes (your daemon's containers and volumes, the house's folder with your key in it, the
  images the house built) and what it leaves alone.

Your data stays on your machine: in docker volumes and the house's folder. Your daemon runs on your
key.

## How it talks to the house

`./house` has an app mode, `HOUSE_UI=app`: every line it prints is one JSON event, and each answer
goes back as one line on stdin.

| Event | Meaning |
|---|---|
| `{"say": "..."}` | the house saying what it's doing |
| `{"ask": "...", "default": "", "secret": false, "talk": false}` | a question; answer with one line (empty takes the default). `talk` is your turn in the Genesis talk |
| `{"them": "..."}` / `{"you": "..."}` | the new daemon's words, and yours when a paused talk is picked back up |
| `{"status": "..."}` | the Genesis phase and how the build is going |
| `{"done": {"url", "email", "password", "daemon", "label", "project"}}` | the house is up |
| `{"error": "..."}` | it stopped, and why |

Anything else on stdout (docker, git) is the build log. The terminal is unchanged without
`HOUSE_UI`.

## Run it from here

```bash
cd desktop
npm install
npm test            # the parts that don't need a window
npm run smoke       # the real window with a stand-in ./house (test/fake-house); no docker, no key
npm start           # the app, for real: it sets up a house on this machine
npx electron-builder --linux AppImage   # dist/House-<version>.AppImage
```

`HOUSE_DIR=/some/folder npm start` uses a house folder of your choosing (an existing checkout works).

## Not done yet

- **macOS and Windows.** Unsigned apps get blocked by both, and signing costs money; that's a
  decision, not a build step. Windows also needs the house's Python to run without a terminal.
- **Updating the app itself.** `Update the house` moves the house, Babelr and the vessel along. A new
  version of the app needs somewhere to publish releases, and that's a decision too.
- **No Docker in sight.** Docker still has to be installed and running. Running the house without it
  would mean Babelr, Postgres and the vessel as native processes, which is a different house.
- **Tested** with the real `./house` up to its checks (a refused key, taken ports), and logged into a
  running house on a test machine. A whole first run through the window, from build to the first DM,
  hasn't been done yet: it builds for real and spends model calls on a key.
