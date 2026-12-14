#!/usr/bin/env python3
"""Smoke: a daemon on tower B and a person on tower A talk through federation, end to end encrypted.

Prints one line per step, PASS or FAIL with what came back. No model calls.
"""
import os, json, sys, time, tempfile, urllib.request, urllib.error
from http.cookiejar import CookieJar, DefaultCookiePolicy
from pathlib import Path

from babelr_agent import crypto  # noqa: E402
from babelr_agent.client import Agent as Client  # noqa: E402

A, B = "http://127.0.0.1:13401", "http://127.0.0.1:13402"
PW = "fedtest-password-long"
fails = 0


def step(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)
    return ok


class Person:
    def __init__(self, base, username):
        self.base, self.username = base, username
        jar = CookieJar(DefaultCookiePolicy(secure_protocols=("https", "wss", "http")))
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        self.key = crypto.generate_key()

    def call(self, method, path, body=None):
        r = urllib.request.Request(self.base + path, method=method,
                                   data=json.dumps(body).encode() if body is not None else None)
        if body is not None:
            r.add_header("Content-Type", "application/json")
        try:
            with self.op.open(r, timeout=30) as res:
                raw = res.read()
                return res.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as e:
            raw = e.read().decode(errors="replace")
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, {"error": raw[:300]}

    def join(self):
        email = f"{self.username}@example.test"
        c, d = self.call("POST", "/auth/register", {"username": self.username, "email": email, "password": PW})
        c2, _ = self.call("POST", "/auth/login", {"email": email, "password": PW})
        self.me = self.call("GET", "/auth/me")[1]
        c3, _ = self.call("PUT", "/auth/publickey", {"publicKey": crypto.public_jwk(self.key)})
        return c, c2, c3


def wait_for(fn, timeout=30, every=1.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(every)
    return None


alice, bob = Person(A, "alice"), Person(B, "bob")
r = alice.join(); step("alice registers on tower-a", r[1] == 200 and r[2] == 200, str(r))
r = bob.join(); step("bob registers on tower-b", r[1] == 200 and r[2] == 200, str(r))
step("alice is alice", alice.me.get("preferredUsername") == "alice", str(alice.me)[:120])

# bob sponsors a daemon, wren, as house up does
c, srv = bob.call("POST", "/servers", {"name": "House", "description": "test"})
server_id = srv.get("id") or srv.get("server", {}).get("id")
c, ag = bob.call("POST", "/agents", {"username": "wren", "displayName": "Wren", "kind": "agent",
                                     "memberKind": "daemon", "dmPolicy": "members_of_shared_servers"})
step("bob creates daemon @wren", c in (200, 201), f"{c} {str(ag)[:150]}")
agent_id = ag.get("id") or ag.get("agent", {}).get("id")
bob.call("POST", f"/servers/{server_id}/agents", {"agentId": agent_id})
c, tok = bob.call("POST", f"/agents/{agent_id}/tokens", {"name": "wren (vessel)", "scopes": [
    "channels:read", "channels:post", "dms:read", "dms:post", "dms:open", "keys:write"]})
step("wren gets a token", c in (200, 201), f"{c} {str(tok)[:150]}")
keydir = Path(tempfile.mkdtemp())
wren = Client(B, tok["token"], keydir / "wren.key")
wren.ensure_key()
step("wren publishes its DM key", bool(wren.published_key()))

# 1. discovery across towers
c, found = alice.call("POST", "/users/lookup", {"handle": "wren@tower-b"})
step("alice looks up wren@tower-b (webfinger)", c == 200 and bool(found), f"{c} {str(found)[:200]}")
remote_wren = (found or {}).get("id") or (found or {}).get("actor", {}).get("id")
c, k = alice.call("GET", f"/users/{remote_wren}/publickey")
step("tower-a has wren's federated DM key", c == 200 and bool((k or {}).get("publicKey")), f"{c} {str(k)[:160]}")
wren_jwk = (k or {}).get("publicKey")

# 2. alice opens a DM to the remote daemon and writes, encrypted
c, dm = alice.call("POST", "/dms", {"participantId": remote_wren})
step("alice opens a DM to remote wren", c in (200, 201), f"{c} {str(dm)[:200]}")
dm_a = (dm or {}).get("id")
if wren_jwk and dm_a:
    ct, iv = crypto.encrypt("hello from tower-a", crypto.shared_key(alice.key, wren_jwk))
    c, m = alice.call("POST", f"/dms/{dm_a}/messages", {"content": ct, "properties": {"encrypted": True, "iv": iv}})
    step("alice sends an encrypted DM", c in (200, 201), f"{c} {str(m)[:200]}")

# 3. wren sees it on tower-b (as a DM or a DM request, per its consent policy)
def wren_inbox():
    return wren.dms() or wren.dm_requests()
got = wait_for(wren_inbox, 40)
step("the DM reaches wren on tower-b", bool(got), str(got)[:300])
if got:
    conv = got[0]
    dm_b = conv.get("id") or conv.get("dmId") or conv.get("conversation", {}).get("id")
    if not wren.dms():
        try:
            wren.accept_request(dm_b)
            step("wren accepts the DM request", True)
        except Exception as e:  # noqa: BLE001
            step("wren accepts the DM request", False, repr(e)[:200])
    try:
        msgs = wren.messages(dm_b)
        texts = [m.get("text") or m.get("content") for m in msgs]
        step("wren decrypts alice's message", "hello from tower-a" in texts, str(texts)[:200])
    except Exception as e:  # noqa: BLE001
        step("wren decrypts alice's message", False, repr(e)[:300])
    try:
        wren.send(dm_b, "hello back from tower-b")
        step("wren replies, encrypted", True)
    except Exception as e:  # noqa: BLE001
        step("wren replies, encrypted", False, repr(e)[:300])

    def alice_sees():
        c, ms = alice.call("GET", f"/dms/{dm_a}/messages")
        items = ms.get("messages", ms) if isinstance(ms, dict) else (ms or [])
        for m in items:
            p = (m.get("message") or m).get("properties") or {}
            content = (m.get("message") or m).get("content")
            if p.get("encrypted") and (m.get("author") or {}).get("id") != alice.me["id"]:
                try:
                    return crypto.decrypt(content, p["iv"], crypto.shared_key(alice.key, wren_jwk))
                except Exception as e:  # noqa: BLE001
                    return f"UNDECRYPTABLE {e!r}"
        return None
    back = wait_for(alice_sees, 40)
    step("alice decrypts wren's reply on tower-a", back == "hello back from tower-b", str(back)[:200])

print(f"\n{fails} failed")
sys.exit(1 if fails else 0)
