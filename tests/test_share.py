"""Direct-share installer: one capped key per recipient, never the house's own."""
import importlib.machinery
import importlib.util
import stat
import subprocess
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_loader = importlib.machinery.SourceFileLoader("house_share", str(ROOT / "tools" / "share"))
_spec = importlib.util.spec_from_loader("house_share", _loader)
S = importlib.util.module_from_spec(_spec)
_loader.exec_module(S)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A throwaway git repo standing in for the house (tests never touch real repos)."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    r = tmp_path / "house"
    r.mkdir()
    (r / "house").write_text("#!/bin/sh\n")
    (r / "README.md").write_text("hi\n")
    (r / ".gitignore").write_text("house.env\n")
    (r / "house.env").write_text("ANTHROPIC_API_KEY=sk-own\n")
    run = lambda *a: subprocess.run(["git", "-C", str(r), *a], check=True, capture_output=True)
    run("init", "-q")
    run("add", ".")
    run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x")
    return r


def keyfile(tmp_path, key, name="k.env"):
    f = tmp_path / name
    f.write_text(f"# made in the capped workspace\nANTHROPIC_API_KEY='{key}'\n")
    return f


def test_bundle_carries_their_key_and_the_house(repo, tmp_path):
    led = tmp_path / "led.json"
    out = S.bundle("Ada at Example Co", keyfile(tmp_path, "sk-ada"), "share-ada", 20,
                   tmp_path / "out", root=repo, ledger=led, today="2026-12-15")
    assert out.name == "house-for-ada-at-example-co-2026-12-15.tar.gz"
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    with tarfile.open(out) as t:
        names = t.getnames()
        env = t.extractfile("house/house.env").read().decode()
        assert t.getmember("house/house.env").mode == 0o600
    assert "house/house" in names and "house/README.md" in names
    assert "ANTHROPIC_API_KEY=sk-ada\n" in env and "sk-own" not in env
    assert "Ada at Example Co" in env and "$20 a month" in env
    row = S.load_ledger(led)[0]
    assert row["key_name"] == "share-ada" and row["cap_usd"] == 20 and row["revoked"] is None
    assert "sk-ada" not in led.read_text()          # a hash, never the key
    assert stat.S_IMODE(led.stat().st_mode) == 0o600


def test_refuses_the_house_own_key(repo, tmp_path):
    with pytest.raises(S.ShareError, match="this house runs on"):
        S.bundle("Ada", keyfile(tmp_path, "sk-own"), "x", 20, tmp_path, root=repo, ledger=tmp_path / "l.json")


def test_refuses_the_shell_key(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-shell")
    with pytest.raises(S.ShareError, match="this house runs on"):
        S.bundle("Ada", keyfile(tmp_path, "sk-shell"), "x", 20, tmp_path, root=repo, ledger=tmp_path / "l.json")


def test_one_key_per_recipient(repo, tmp_path):
    led = tmp_path / "l.json"
    S.bundle("Ada", keyfile(tmp_path, "sk-a"), "a", 20, tmp_path / "o", root=repo, ledger=led)
    with pytest.raises(S.ShareError, match="already given to Ada"):
        S.bundle("Bo", keyfile(tmp_path, "sk-a", "b.env"), "b", 20, tmp_path / "o", root=repo, ledger=led)
    with pytest.raises(S.ShareError, match="already has an open share"):
        S.bundle("Ada", keyfile(tmp_path, "sk-a2", "c.env"), "a2", 20, tmp_path / "o", root=repo, ledger=led)
    S.revoke("Ada", ledger=led, today="2026-12-20")
    S.bundle("Ada", keyfile(tmp_path, "sk-a2", "c.env"), "a2", 20, tmp_path / "o", root=repo, ledger=led)
    lines = S.listing(ledger=led)
    assert any("revoked 2026-12-20" in l for l in lines) and any("a2, cap $20/month" in l for l in lines)


def test_needs_a_cap(repo, tmp_path):
    with pytest.raises(S.ShareError, match="more than 0"):
        S.bundle("Ada", keyfile(tmp_path, "sk-a"), "a", 0, tmp_path, root=repo, ledger=tmp_path / "l.json")


def test_revoke_without_a_share(tmp_path):
    with pytest.raises(S.ShareError, match="No open share"):
        S.revoke("Nobody", ledger=tmp_path / "l.json")


def test_bundled_env_reads_as_house_up_reads_it(repo, tmp_path):
    """The house CLI's own read_env takes the key from the shipped house.env."""
    hl = importlib.machinery.SourceFileLoader("house_cli_s", str(ROOT / "house"))
    hs = importlib.util.spec_from_loader("house_cli_s", hl)
    H = importlib.util.module_from_spec(hs)
    hl.exec_module(H)
    out = S.bundle("Ada", keyfile(tmp_path, "sk-ada"), "a", 20, tmp_path / "o", root=repo,
                   ledger=tmp_path / "l.json")
    with tarfile.open(out) as t:
        t.extractall(tmp_path / "x", filter="data")
    assert H.read_env(tmp_path / "x" / "house" / "house.env")["ANTHROPIC_API_KEY"] == "sk-ada"
