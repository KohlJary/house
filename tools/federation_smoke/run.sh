#!/bin/sh
# Federation smoke test: two towers, a person on one and a daemon on the other, an
# end-to-end encrypted DM each way. No model calls, no API key. About a minute once
# the Babelr image exists (the first build is the slow part).
#
#   ./run.sh                  build the image from ../../src/babelr (or BABELR_SRC), run, tear down
#   IMG=my-babelr ./run.sh    use an image you already have
#   KEEP=1 ./run.sh           leave the towers running afterwards (./rig.sh down to stop)
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="${BABELR_SRC:-$HERE/../../src/babelr}"
export IMG="${IMG:-fedtest-babelr}"
if ! docker image inspect "$IMG" >/dev/null 2>&1; then
  [ -f "$SRC/Dockerfile" ] || { echo "No Babelr source at $SRC (set BABELR_SRC, or run ./house up once)."; exit 2; }
  echo "Building $IMG from $SRC (slow the first time) ..."
  docker build -q -t "$IMG" "$SRC" >/dev/null
fi
"$HERE/rig.sh" down
[ -n "$KEEP" ] || trap '"$HERE/rig.sh" down' EXIT
"$HERE/rig.sh" up
printf 'Waiting for both towers '
for i in $(seq 1 60); do
  a=$(curl -s -o /dev/null -w '%{http_code}' 127.0.0.1:13401/health || true)
  b=$(curl -s -o /dev/null -w '%{http_code}' 127.0.0.1:13402/health || true)
  [ "$a$b" = 200200 ] && break; printf .; sleep 3
done; echo
[ "$a$b" = 200200 ] || { echo "Towers didn't come up:"; docker logs --tail 30 babelr-a; exit 1; }
VENV="$HERE/.run/venv"
if [ ! -x "$VENV/bin/python" ]; then
  python3 -m venv "$VENV"
  if [ -d "$SRC/packages/agent-client-py" ]; then
    "$VENV/bin/pip" install -q "$SRC/packages/agent-client-py"
  else
    "$VENV/bin/pip" install -q babelr-agent
  fi
fi
"$VENV/bin/python" "$HERE/drive.py"
