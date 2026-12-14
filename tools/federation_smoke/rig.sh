#!/bin/sh
# Two Babelr towers federating, in the production shape: NODE_ENV=production (https
# ActivityPub ids), each tower behind TLS at its own name. One Caddy answers as tower-a
# and tower-b with an internal CA that both Babelrs trust. Its own docker network and
# containers (fedtest-*), host ports 13401/13402 on 127.0.0.1; touches nothing else.
#
#   IMG=<a Babelr image> ./rig.sh up     (./run.sh builds one from ../../src/babelr)
#   ./rig.sh down
set -e
IMG=${IMG:-fedtest-babelr}
NET=fedtest-net
D="$(cd "$(dirname "$0")" && pwd)/.run"
mkdir -p "$D"
case "$1" in
up)
  docker network create $NET >/dev/null 2>&1 || true
  cat > "$D/Caddyfile" <<'EOF'
{
	local_certs
	skip_install_trust
}
tower-a {
	reverse_proxy babelr-a:3000
}
tower-b {
	reverse_proxy babelr-b:3000
}
EOF
  docker run -d --name fedtest-caddy --network $NET --network-alias tower-a --network-alias tower-b \
    -v "$D/Caddyfile:/etc/caddy/Caddyfile:ro" caddy:2 >/dev/null
  for t in a b; do
    docker run -d --name fedtest-pg-$t --network $NET -e POSTGRES_USER=babelr \
      -e POSTGRES_PASSWORD=fedtest -e POSTGRES_DB=babelr postgres:17 >/dev/null
  done
  for t in a b; do
    for i in $(seq 1 30); do docker exec fedtest-pg-$t pg_isready -U babelr >/dev/null 2>&1 && break; sleep 1; done
  done
  for i in $(seq 1 30); do
    docker exec fedtest-caddy test -f /data/caddy/pki/authorities/local/root.crt && break; sleep 1
  done
  docker cp fedtest-caddy:/data/caddy/pki/authorities/local/root.crt "$D/root.crt"
  chmod 644 "$D/root.crt"
  p=13401
  for t in a b; do
    docker run -d --name babelr-$t --network $NET -p 127.0.0.1:$p:3000 \
      -e DATABASE_URL=postgresql://babelr:fedtest@fedtest-pg-$t:5432/babelr \
      -e SESSION_SECRET=$(openssl rand -hex 32) -e BABELR_DOMAIN=tower-$t \
      -e NODE_ENV=production -e PORT=3000 -e HOST=0.0.0.0 \
      -e NODE_EXTRA_CA_CERTS=/ca/root.crt -v "$D/root.crt:/ca/root.crt:ro" $IMG >/dev/null
    p=$((p+1))
  done
  ;;
down)
  docker rm -f babelr-a babelr-b fedtest-pg-a fedtest-pg-b fedtest-caddy >/dev/null 2>&1 || true
  docker network rm $NET >/dev/null 2>&1 || true
  ;;
esac
