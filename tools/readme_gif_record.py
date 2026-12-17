# SPDX-License-Identifier: MIT
"""Record a real ./house up, as a made-up stranger (Maya), to an asciicast v2 file, for the
README's GIF (readme_gif.py turns it into one).

  git clone https://github.com/KohlJary/house.git /tmp/rec/house
  ANTHROPIC_API_KEY=... python3 tools/readme_gif_record.py /tmp/rec/house run.cast

It runs as its own compose project (housegif, ports 3091/8091) and spends a few cents of the
key's model calls. The key is typed at the hidden prompt (getpass, no echo), and the recording
is checked for it before it's written. The first line is the command, "$ ./house up", as typed;
everything after it is the house's own output and Maya's typing. Take the scratch house down afterwards:
cd /tmp/rec/house && docker compose -p housegif down -v (containers and volumes), then
docker rmi housegif-vessel housegif-babelr."""
import json, os, pty, re, select, sys, time
CLONE, OUT = sys.argv[1], sys.argv[2]   # a fresh clone of the house, and where the .cast goes
KEY = os.environ.pop("ANTHROPIC_API_KEY")
LINES = [
    "hi. I'm Maya. I work nights as a nurse, so I'm mostly awake when everyone else is asleep.",
    "someone to talk to after a shift, I think. someone who remembers what happened last week.",
    "I keep a list of every bird I've seen from the hospital roof. 41 so far. a kestrel last night.",
    "be honest with me, don't flatter me. and be curious. I like being asked things.",
    "that sounds right. what would you like to be called?",
    "I like it. it's yours.",
]
FILLER = ["go on, I'm listening.", "whatever feels like yours."]
env = {k: v for k, v in os.environ.items() if not k.startswith("HOUSE_")}
env.update(HOUSE_PROJECT="housegif", HOUSE_BABELR_PORT="3091", HOUSE_VESSEL_PORT="8091",
           TERM="xterm-256color", COLUMNS="100", LINES="32",
           USER="maya", LOGNAME="maya")  # the username prompt's default is the login name
pid, fd = pty.fork()
if pid == 0:
    os.chdir(CLONE)
    os.execvpe("./house", ["./house", "up"], env)
import fcntl, termios, struct
fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 32, 100, 0, 0))
t0 = time.time(); events = [[0.0, "o", "$ ./house up\r\n"]]; buf = ""; said = 0
def out(data): events.append([round(time.time() - t0, 3), "o", data])
def typ(text):
    for ch in text:
        os.write(fd, ch.encode()); time.sleep(0.035)
    os.write(fd, b"\r")
while True:
    r, _, _ = select.select([fd], [], [], 1.0)
    if fd in r:
        try: data = os.read(fd, 65536).decode("utf-8", "replace")
        except OSError: break
        if not data: break
        out(data); buf = (buf + data)[-2000:]
        tail = buf.rstrip(" ")
        if re.search(r"API key \(console\.anthropic\.com\)[^\n]*:\s*$", buf):
            time.sleep(0.8); os.write(fd, (KEY + "\r").encode()); buf = ""
        elif re.search(r"username in the house \[[^\]]*\]:\s*$", buf):
            time.sleep(0.8); typ("maya"); buf = ""
        elif buf.endswith("you: "):
            time.sleep(1.5)
            line = LINES[said] if said < len(LINES) else FILLER[(said - len(LINES)) % 2]
            said += 1; typ(line); buf = ""
            if said > 14: os.write(fd, b"/quit\r")
    if os.waitpid(pid, os.WNOHANG)[0]: 
        break
blob = json.dumps(events)
assert KEY not in blob and KEY[10:30] not in blob, "key in recording"
with open(OUT, "w") as f:
    f.write(json.dumps({"version": 2, "width": 100, "height": 32, "timestamp": int(t0)}) + "\n")
    for e in events: f.write(json.dumps(e) + "\n")
print("events", len(events), "seconds", round(time.time() - t0))
