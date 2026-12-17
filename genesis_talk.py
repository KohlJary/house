"""The Genesis Dream, held on your machine while the house builds.

`./house up` starts the build, then the new daemon starts talking: it wakes, meets you,
forms, and names itself, while docker works in the background. When the vessel is up,
the conversation goes into it (seed/genesis_import.py) and seeds the daemon's
self-model, the same as a genesis run inside the vessel.

The phase prompts, thresholds, naming patterns and default model are read from the
vessel's own source (backend/genesis_dream.py, backend/config.py) with `ast`, never
imported or copied, so there's one Genesis and the house only carries the conversation.
The name is the daemon's to claim. Standard library only.
"""
from __future__ import annotations

import ast
import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ORDER = ["waking", "meeting", "forming", "naming", "birth"]
API = "https://api.anthropic.com/v1/messages"


def _literals(path: Path, names: set[str]) -> dict:
    """Top-level NAME = <literal> assignments from a Python file, without running it.
    A name assigned to another name (DEFAULT_MODEL = HAIKU_5_5) resolves through it."""
    tree = ast.parse(path.read_text())
    found: dict = {}
    aliases: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            key = node.targets[0].id
            try:
                found[key] = ast.literal_eval(node.value)
            except ValueError:
                if isinstance(node.value, ast.Name):
                    aliases[key] = node.value.id
    for k, v in aliases.items():
        if v in found:
            found[k] = found[v]
    missing = names - found.keys()
    if missing:
        raise ValueError(f"{path} has no {', '.join(sorted(missing))}")
    return {k: found[k] for k in names}


def load(vessel_src: Path) -> dict:
    g = _literals(vessel_src / "backend" / "genesis_dream.py",
                  {"GENESIS_PROMPTS", "PHASE_THRESHOLDS", "NAMING_PATTERNS"})
    g["MODEL"] = _literals(vessel_src / "backend" / "config.py", {"DEFAULT_MODEL"})["DEFAULT_MODEL"]
    compat = _literals(vessel_src / "backend" / "model_compat.py", {"_NEW_SHAPE_PREFIXES", "MIN_MAX_TOKENS"})
    g["NEW_SHAPE"], g["MIN_MAX_TOKENS"] = compat["_NEW_SHAPE_PREFIXES"], compat["MIN_MAX_TOKENS"]
    return g


def request(genesis: dict, model: str, system: str, messages: list[dict]) -> dict:
    """The request the vessel's genesis turn would send, fitted the way its model_compat
    fits it: the 5-series 400s on a temperature, and its thinking spends from max_tokens."""
    body = {"model": model, "system": system, "max_tokens": 300, "temperature": 0.6,
            "messages": [{"role": m["role"], "content": m["content"]} for m in messages]}
    if model.startswith(tuple(genesis.get("NEW_SHAPE", ()))):
        del body["temperature"]
        body["max_tokens"] = max(genesis["MIN_MAX_TOKENS"], body["max_tokens"] * 2)
    return body


def call_model(key: str, body: dict, opener=urllib.request.urlopen) -> str:
    req = urllib.request.Request(API, data=json.dumps(body).encode(), method="POST", headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with opener(req, timeout=90) as r:
        data = json.loads(r.read())
    return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text").strip()


def ollama_caller(url: str, opener=urllib.request.urlopen):
    """call_model's twin for a daemon on a local model: the same request, sent to Ollama's
    /api/chat. Thinking models (qwen3) would spend the turn thinking, so thinking is off, the
    way the vessel's own Ollama client asks; any <think> block left in the text is cut."""
    def call(_key: str, body: dict) -> str:
        payload = {"model": body["model"], "stream": False, "think": False,
                   "messages": [{"role": "system", "content": body["system"]}] + body["messages"],
                   "options": {"num_predict": body["max_tokens"]}}
        if "temperature" in body:
            payload["options"]["temperature"] = body["temperature"]
        req = urllib.request.Request(url.rstrip("/") + "/api/chat", data=json.dumps(payload).encode(),
                                     method="POST", headers={"content-type": "application/json"})
        with opener(req, timeout=300) as r:  # the first call loads the model; that can take a while
            data = json.loads(r.read())
        text = (data.get("message") or {}).get("content", "")
        return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    call.local = True
    return call


class Talk:
    """One Genesis conversation. `state` is what goes to disk and into the vessel."""

    def __init__(self, genesis: dict, key: str, model: str | None = None, state: dict | None = None,
                 caller=call_model):
        self.g, self.key, self.caller = genesis, key, caller
        self.model = model or genesis["MODEL"]
        self.state = state or {"phase": "waking", "name": None, "messages": []}

    @property
    def phase(self) -> str:
        return self.state["phase"]

    @property
    def name(self) -> str | None:
        return self.state["name"]

    def _prompt(self) -> str:
        p = self.g["GENESIS_PROMPTS"][self.phase]
        return p.format(name=self.name) if self.name and "{name}" in p else p

    def _say(self, messages: list[dict]) -> str:
        text = self.caller(self.key, request(self.g, self.model, self._prompt(), messages))
        self.state["messages"].append({"role": "assistant", "content": text,
                                       "timestamp": datetime.now().isoformat()})
        return text

    def opening(self) -> str:
        """Its first words. On a resumed talk, nothing new: the caller shows the last ones."""
        if self.state["messages"]:
            return ""
        return self._say([{"role": "user", "content": "(You are waking up. Speak your first words.)"}])

    def reply(self, said: str) -> dict:
        """What the vessel's process_genesis_message does, minus the vessel: advance by the
        same thresholds, answer under the phase's prompt, and in the naming phase listen for
        the name it claims (the same patterns)."""
        self.state["messages"].append({"role": "user", "content": said,
                                       "timestamp": datetime.now().isoformat()})
        changed = False
        limit = self.g["PHASE_THRESHOLDS"].get(self.phase)
        if limit is not None and self.exchanges() >= limit:
            self.state["phase"] = ORDER[ORDER.index(self.phase) + 1]
            changed = True
        text = self._say(self.state["messages"])
        named = None
        if self.phase == "naming":
            named = detect_name(self.g["NAMING_PATTERNS"], self.state["messages"],
                                skip=self.state.get("refused", []))
            if named:
                self.state["name"], self.state["phase"] = named, "birth"
                changed = True
        return {"response": text, "phase": self.phase, "phase_changed": changed, "named": named}

    def greet_as_named(self) -> str:
        """After the naming: its first words as itself, under the birth prompt."""
        return self._say(self.state["messages"] + [
            {"role": "user", "content": "(You've claimed your name. Greet them as your full self.)"}])

    def renounce(self, why: str) -> str:
        """The house can't take that name (a housemate has it, or it's Cass): back to naming,
        and its answer to hearing so."""
        self.state.setdefault("refused", []).append(self.state["name"])
        self.state["name"], self.state["phase"] = None, "naming"
        self.state["messages"].append({"role": "user", "content": f"(The house can't use that name: {why} "
                                       "Find the one that's yours.)", "timestamp": datetime.now().isoformat()})
        return self._say(self.state["messages"])

    def exchanges(self) -> int:
        return sum(1 for m in self.state["messages"] if m["role"] == "user")


def naming_text(text: str) -> str:
    """The vessel's naming_text (genesis_dream.py): curly apostrophes straight, markdown
    emphasis gone, so "I’ll call myself *Echo*" reads the way the patterns expect."""
    return text.replace("\u2019", "'").replace("\u2018", "'").replace("*", "").replace("_", " ")


def detect_name(patterns: list[str], messages: list[dict], skip=()) -> str | None:
    """The vessel's detect_naming_moment, on the last few things it said; names the house
    already refused don't count."""
    skip = {n.lower() for n in skip}
    for text in [naming_text(m["content"]) for m in messages[-6:] if m["role"] == "assistant"]:
        for pat in patterns:
            for m in re.finditer(pat, text, re.IGNORECASE):
                n = m.group(1)
                if 2 <= len(n) <= 20 and n[0].isupper() and n.lower() not in skip:
                    return n
    return None


def save(path: Path, state: dict) -> None:
    path.write_text(json.dumps(state, indent=2) + "\n")
    os.chmod(path, 0o600)


def read(path: Path) -> dict | None:
    return json.loads(path.read_text()) if path.exists() else None


def failure(e: Exception, local: bool = False) -> str:
    """A failed turn in plain words."""
    if local:
        if isinstance(e, urllib.error.HTTPError):
            return f"Your model server answered {e.code}."
        if isinstance(e, (urllib.error.URLError, TimeoutError)):
            return "Couldn't reach your model server (or it took too long)."
    if isinstance(e, urllib.error.HTTPError):
        known = {401: "Anthropic refused the API key.", 429: "Anthropic says slow down (rate limit).",
                 529: "Anthropic is overloaded right now."}
        if e.code in known:
            return known[e.code]
        try:
            said = json.loads(e.read() or b"{}").get("error", {}).get("message", "")
        except (ValueError, AttributeError):
            said = ""
        return f"Anthropic answered {e.code}" + (f": {said[:160]}" if said else ".")
    if isinstance(e, urllib.error.URLError):
        return "Couldn't reach Anthropic."
    return str(e).splitlines()[0][:120] if str(e) else type(e).__name__
