"""The house CLI: config, preflight and seeding, with docker and Babelr faked."""
import importlib.machinery
import importlib.util
import subprocess
from pathlib import Path

import pytest

_path = str(Path(__file__).resolve().parent.parent / "house")
_loader = importlib.machinery.SourceFileLoader("house_cli", _path)
_spec = importlib.util.spec_from_loader("house_cli", _loader)
H = importlib.util.module_from_spec(_spec)
_loader.exec_module(H)

ENV = {"ANTHROPIC_API_KEY": "sk-ant-x", "HOUSE_DAEMON_NAME": "Wren", "HOUSE_OWNER": "sam"}


def test_a_new_daemon_cant_take_a_house_members_name():
    for taken in ("Cass", "cass", "RoboKohl", "Daedalus", "Kohl"):
        assert "its own name" in H.check_daemon_name(taken)
    assert H.check_daemon_name("Wren") is None
    assert H.check_daemon_name("x") and H.check_daemon_name("")


def test_config_asks_only_for_what_is_missing_and_keeps_secrets(monkeypatch):
    monkeypatch.setattr(H, "ask", lambda *a, **k: pytest.fail("asked"))
    v = H.gather_config({}, env=ENV)
    assert (v["DAEMON_NAME"], v["DAEMON_LABEL"], v["OWNER_USERNAME"]) == ("Wren", "wren", "sam")
    assert len(v["OWNER_PASSWORD"]) >= 12 and v["SESSION_SECRET"] != v["JWT_SECRET_KEY"]
    again = H.gather_config(v, env={})
    assert again == v  # a second `up` changes nothing


def test_config_refuses_a_bad_key_and_cass(monkeypatch):
    with pytest.raises(SystemExit, match="Anthropic API key"):
        H.gather_config({}, env={**ENV, "ANTHROPIC_API_KEY": "nope"})
    with pytest.raises(SystemExit, match="its own name"):
        H.gather_config({}, env={**ENV, "HOUSE_DAEMON_NAME": "Cass"})


def test_env_file_is_private(tmp_path):
    p = tmp_path / "house.env"
    H.write_env({"A": "1"}, p)
    assert p.stat().st_mode & 0o077 == 0 and H.read_env(p) == {"A": "1"}


def _run(results):
    def run(cmd, **kw):
        key = " ".join(cmd[:3])
        rc, err = results.get(key, (0, ""))
        return subprocess.CompletedProcess(cmd, rc, stdout="", stderr=err)
    return run


def test_preflight_names_each_problem_in_plain_words(monkeypatch):
    v = H.gather_config({}, env=ENV)
    monkeypatch.setattr(H, "_port_taken", lambda p: p == 3000)
    got = H.preflight(v, run=_run({"docker info": (1, "permission denied while trying to connect")}),
                      which=lambda n: "/usr/bin/" + n)
    assert any("docker group" in p for p in got)
    assert any("Port 3000 is taken" in p and "BABELR_PORT" in p for p in got)
    monkeypatch.setattr(H, "_port_taken", lambda p: False)
    got = H.preflight(v, run=_run({}), which=lambda n: None if n == "docker" else "/x", apt=False)
    assert got == ["docker isn't installed. (https://docs.docker.com/engine/install/)"]


def test_on_ubuntu_each_missing_piece_names_its_apt_line():
    got = H.machine_problems(run=_run({}), which=lambda n: None, apt=True)
    assert got == ["git isn't installed. Install it: sudo apt install git",
                   "docker isn't installed. Install it: sudo apt install docker.io docker-compose-v2"]
    got = H.machine_problems(run=_run({"docker compose version": (1, "unknown command")}),
                             which=lambda n: "/usr/bin/" + n, apt=True)
    assert got == ["docker is here but its compose plugin isn't. Install it: sudo apt install docker-compose-v2"]


def test_apt_system_reads_os_release(tmp_path):
    f = tmp_path / "os-release"
    f.write_text('NAME="Ubuntu"\nID=ubuntu\nID_LIKE=debian\n')
    assert H._apt_system(f)
    f.write_text('NAME="Linux Mint"\nID=linuxmint\nID_LIKE="ubuntu debian"\n')
    assert H._apt_system(f)
    f.write_text("ID=arch\n")
    assert not H._apt_system(f)
    assert not H._apt_system(tmp_path / "missing")


def test_up_without_docker_says_so_before_asking_anything(monkeypatch):
    # 2026-12-16, a bare Ubuntu: up asked for the key, then died in a traceback on `docker`.
    monkeypatch.setattr(H, "machine_problems", lambda: ["docker isn't installed. Install it: x"])
    monkeypatch.setattr(H, "ask", lambda *a, **k: pytest.fail("asked before checking the machine"))
    with pytest.raises(H.HouseError, match="docker isn't installed"):
        H.cmd_up(None)


def test_project_running_is_false_without_docker():
    def missing(cmd, **kw):
        raise FileNotFoundError(2, "No such file or directory", "docker")
    assert H._project_running("house", run=missing) is False


class FakeBabelr:
    def __init__(self):
        self.calls, self.users, self.servers, self.agents = [], {}, [], []

    def call(self, method, path, body=None, token=None, ok=None):
        self.calls.append((method, path))
        if path == "/auth/register":
            if body["username"] in self.users:
                return 409, {"error": "Username already taken"}
            self.users[body["username"]] = body
            return 201, {"id": "u1"}
        if path == "/auth/login":
            return (200, {}) if any(u["password"] == body["password"] for u in self.users.values()) \
                else (401, {"error": "bad"})
        if path == "/auth/me":
            return 200, {"id": "u1"}
        if path == "/servers":
            if method == "GET":
                return 200, self.servers
            self.servers.append({"id": "s1", "name": body["name"]})
            return 201, {"id": "s1"}
        if path == "/agents":
            if method == "GET":
                return 200, self.agents
            self.agents.append({"id": "a1", "preferredUsername": body["username"]})
            assert body["username"] == "wren" and body["displayName"] == "Wren"
            assert body["memberKind"] == "daemon"
            return 201, {"id": "a1"}
        if path == "/servers/s1/agents":
            return 201, {}
        if path == "/agents/a1/tokens":
            assert "dms:read" in body["scopes"] and "channels:post" in body["scopes"]
            return 201, {"token": "tok-secret"}
        raise AssertionError(path)


def test_seed_makes_owner_server_agent_and_token_once():
    v = H.gather_config({}, env=ENV)
    api, placed = FakeBabelr(), []
    state = H.seed(v, {}, api, lambda tok, owner: placed.append((tok, owner)))
    assert placed == [("tok-secret", "sam")]
    assert state["server_id"] == "s1" and state["agent_id"] == "a1" and state["token_placed"]
    n = len(api.calls)
    state = H.seed(v, state, api, lambda *a: pytest.fail("token minted twice"))
    assert ("POST", "/agents") not in api.calls[n:] and ("POST", "/servers") not in api.calls[n:]


def test_seed_explains_a_changed_password():
    v = H.gather_config({}, env=ENV)
    api = FakeBabelr()
    api.users["sam"] = {"password": "something else"}
    with pytest.raises(SystemExit, match="OWNER_PASSWORD"):
        H.seed(v, {}, api, lambda *a: None)


def test_house_env_wins_over_the_shell():
    """A key exported in the shell must never replace the one in house.env."""
    env = H.compose_env({"ANTHROPIC_API_KEY": "sk-ant-house"}, base={"ANTHROPIC_API_KEY": "sk-ant-shell",
                                                                      "PATH": "/bin"})
    assert env["ANTHROPIC_API_KEY"] == "sk-ant-house" and env["PATH"] == "/bin"


def test_every_compose_call_uses_that_env(monkeypatch):
    seen = []
    monkeypatch.setattr(H.subprocess, "run", lambda cmd, **kw: seen.append(kw.get("env")) or
                        subprocess.CompletedProcess(cmd, 0, "", ""))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-shell")
    v = {"HOUSE_PROJECT": "t", "ANTHROPIC_API_KEY": "sk-ant-house"}
    H.compose(v, "ps")
    H.place_token_in_vessel(v)("tok", "sam")
    assert [e["ANTHROPIC_API_KEY"] for e in seen] == ["sk-ant-house", "sk-ant-house"]


def test_a_refused_key_stops_up_before_building():
    import urllib.error

    def refused(req, timeout=None):
        assert req.get_header("X-api-key") == "sk-ant-bad"
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

    def offline(req, timeout=None):
        raise urllib.error.URLError("no network")

    class OK:
        def __enter__(self): return self
        def __exit__(self, *a): return False

    assert "refused that API key" in H.check_api_key("sk-ant-bad", opener=refused)
    assert H.check_api_key("sk-ant-x", opener=offline) is None
    assert H.check_api_key("sk-ant-x", opener=lambda r, timeout=None: OK()) is None


# ---- members: another daemon in a running house -----------------------------------------

def test_member_slugs_are_folder_names_only():
    assert H.member_dir("fifth").name == "fifth"
    for bad in ("Fifth", "x", "../etc", "a b"):
        with pytest.raises(SystemExit):
            H.member_dir(bad)


def test_a_member_gets_the_next_free_port():
    taken = {8002, 8003}
    assert H.free_port(8002, lambda p: p in taken) == 8004


def test_the_key_comes_from_an_env_file_without_echo(tmp_path, capsys):
    f = tmp_path / ".env"
    f.write_text("OTHER=1\nANTHROPIC_API_KEY='sk-test'\n")
    assert H.key_from_file(str(f)) == "sk-test"
    assert "sk-test" not in capsys.readouterr().out
    (tmp_path / "none.env").write_text("X=1\n")
    with pytest.raises(SystemExit):
        H.key_from_file(str(tmp_path / "none.env"))


def test_member_compose_lets_member_env_beat_the_shell(tmp_path, monkeypatch):
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"], seen["env"] = cmd, kw["env"]
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(H.subprocess, "run", fake_run)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "from-the-shell")
    values = {"ANTHROPIC_API_KEY": "from-member-env", "MEMBER_DIR": str(tmp_path), "HOUSE_PROJECT": "house-member-x"}
    H.member_compose(values, "ps")
    assert seen["env"]["ANTHROPIC_API_KEY"] == "from-member-env"
    assert "member.compose.yml" in " ".join(seen["cmd"]) and "house-member-x" in seen["cmd"]


def test_a_member_starts_unnamed_and_quiet_never_as_cass():
    compose = (Path(H.HERE) / "member.compose.yml").read_text()
    assert "CASS_PROFILE: ${CASS_PROFILE-quiet}" in compose and "network_mode: host" in compose and "HOST: 127.0.0.1" in compose
    assert H.PLACEHOLDER_NAME == "Not yet named"
    assert H.check_daemon_name("Cass")   # genesis can't come out as a house member's name


def test_lent_repos_refresh_and_a_stuck_one_is_named(tmp_path):
    reads = tmp_path / "reads"
    (reads / "project-cass" / ".git").mkdir(parents=True)
    (reads / "babelr" / ".git").mkdir(parents=True)
    (reads / "not-a-repo").mkdir()
    calls = []

    def run(cmd, **kw):
        calls.append(cmd[2])
        return subprocess.CompletedProcess(cmd, 1 if "babelr" in cmd[2] else 0, "", "")

    assert H.refresh_reads(tmp_path, run=run) == ["babelr"]
    assert sorted(Path(c).name for c in calls) == ["babelr", "project-cass"]


def test_member_compose_lends_the_house_repo_copies_read_only():
    text = (Path(__file__).resolve().parents[1] / "member.compose.yml").read_text()
    assert "HOUSE_READS_DIR: /house-repos" in text and ":/house-repos:ro" in text


def test_a_house_that_federates_names_its_domain_on_the_first_run():
    v = H.gather_config({}, env={**ENV, "HOUSE_BABELR_DOMAIN": "chat.example.org"})
    assert v["BABELR_DOMAIN"] == "chat.example.org"
    assert H.gather_config({}, env=ENV)["BABELR_DOMAIN"] == f"localhost:{v['BABELR_PORT']}"
    # Once written it stays: ids already carry it.
    assert H.gather_config(v, env={"HOUSE_BABELR_DOMAIN": "other.example"})["BABELR_DOMAIN"] == "chat.example.org"


def _git(*a, cwd):
    subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True,
                   env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin"})


def _shallow_source(tmp_path):
    """An upstream with two commits and a src/babelr made the way fetch_sources makes it."""
    up = tmp_path / "upstream"
    up.mkdir()
    _git("init", "-q", "-b", "main", cwd=up)
    for n in ("one", "two"):
        (up / "f").write_text(n)
        _git("add", "f", cwd=up)
        _git("commit", "-q", "-m", n, cwd=up)
    src = tmp_path / "src"
    src.mkdir()
    _git("clone", "-q", "--depth", "1", f"file://{up}", str(src / "babelr"), cwd=tmp_path)
    return up, src


def test_update_moves_a_shallow_source_that_git_pull_refuses(tmp_path):
    up, src = _shallow_source(tmp_path)
    (up / "f").write_text("three")
    _git("commit", "-qam", "three", cwd=up)
    assert H.update_sources(src) == ["babelr"]
    assert (src / "babelr" / "f").read_text() == "three"
    assert H.update_sources(src) == []


def test_update_never_overwrites_a_source_someone_changed(tmp_path):
    up, src = _shallow_source(tmp_path)
    (src / "babelr" / "f").write_text("mine")
    (up / "f").write_text("three")
    _git("commit", "-qam", "three", cwd=up)
    with pytest.raises(H.HouseError, match="changes of its own"):
        H.update_sources(src)
    assert (src / "babelr" / "f").read_text() == "mine"


@pytest.mark.parametrize("argv, sub", [
    (["stop"], ["stop"]),
    (["stop", "heartbeat"], ["stop", "heartbeat"]),
    (["go"], ["go"]),
    (["go", "session:research"], ["go", "session:research"]),
    (["autonomy"], ["status"]),
    (["autonomy", "log", "20"], ["log", "20"]),
])
def test_the_kill_switch_runs_inside_the_vessel_without_a_restart(monkeypatch, argv, sub, tmp_path):
    calls = []
    monkeypatch.setattr(H, "MEMBERS", tmp_path)   # no members here (this machine's are real)
    monkeypatch.setattr(H, "read_env", lambda: {"HOUSE_PROJECT": "house"})
    monkeypatch.setattr(H, "compose", lambda values, *a, **kw: calls.append(a) or
                        subprocess.CompletedProcess(a, 0, "", ""))
    H.main(argv)
    assert calls == [("exec", "-T", "vessel", "python", "-m", "autonomy", *sub)]


def test_stop_reaches_every_member_too(monkeypatch, tmp_path):
    """./house stop was only the main vessel; a member's vessel kept running on its own."""
    monkeypatch.setattr(H, "MEMBERS", tmp_path)
    for slug in ("eris", "fifth"):
        (tmp_path / slug).mkdir()
        (tmp_path / slug / "member.env").write_text("ANTHROPIC_API_KEY=sk-ant-x\n")
    (tmp_path / "half-made").mkdir()
    monkeypatch.setattr(H, "read_env", lambda env=None: {"HOUSE_PROJECT": "house"})
    calls = []
    ok = subprocess.CompletedProcess([], 0)
    monkeypatch.setattr(H, "compose", lambda v, *a, **k: calls.append(("house", a)) or ok)
    monkeypatch.setattr(H, "member_compose", lambda v, *a, **k: calls.append((v["HOUSE_PROJECT"], a)) or ok)
    H.cmd_autonomy(type("A", (), {"cmd": "stop", "piece": None, "what": None})())
    assert [c[0] for c in calls] == ["house", "house-member-eris", "house-member-fifth"]
    assert all(c[1][-1] == "stop" for c in calls)
    bad = subprocess.CompletedProcess([], 1)
    monkeypatch.setattr(H, "member_compose", lambda v, *a, **k: bad)
    with pytest.raises(H.HouseError, match="eris, fifth"):
        H.cmd_autonomy(type("A", (), {"cmd": "stop", "piece": None, "what": None})())


# ---------------------------------------------------------------- connect

class ConnectBabelr:
    """Just what connect needs: login, the owner's agents, server membership, tokens."""

    def __init__(self, agents=None):
        self.calls, self.agents = [], list(agents or [])
        self.revoked = set()   # token ids revoked (by disconnect, or from Babelr's AI apps tab)

    def call(self, method, path, body=None, token=None, ok=None):
        self.calls.append((method, path))
        if path == "/auth/login":
            return 200, {}
        if path == "/agents/c1/tokens" and method == "GET":
            ids = [f"t{i}" for i in range(getattr(self, "minted", 0) + 1)]
            return 200, [{"id": i, "revokedAt": "2026-12-15T00:00:00Z" if i in self.revoked else None}
                         for i in ids]
        if path == "/agents":
            if method == "GET":
                return 200, self.agents
            assert body["username"] == "claude" and "memberKind" not in body   # a helper, not a daemon
            self.agents.append({"id": "c1", "preferredUsername": "claude"})
            return 201, {"id": "c1"}
        if path == "/servers/s1/agents":
            return 201, {}
        if path == "/agents/c1/tokens":
            assert "dms:read" in body["scopes"] and "agents:manage" not in body["scopes"]
            assert "plugins:read" in body["scopes"] and "plugins:write" not in body["scopes"]
            self.minted = getattr(self, "minted", 0) + 1
            return 201, {"id": f"t{self.minted}", "token": f"tok-claude-{self.minted}"}
        if path == "/dms":
            assert body == {"participantId": "c1"}
            return 201, {"id": "dm1"}
        if path.startswith("/agents/c1/tokens/t") and method == "DELETE":
            self.revoked.add(path.rsplit("/", 1)[1])
            return 200, {}
        raise AssertionError((method, path))


def test_connect_makes_a_helper_account_and_a_private_token_once(tmp_path):
    v = H.gather_config({}, env=ENV)
    state, api, d = {"server_id": "s1"}, ConnectBabelr(), tmp_path / "claude-desktop"
    st = H.connect_agent(v, state, api, "claude-desktop", d)
    assert st == {"agent_id": "c1", "in_server": True, "token_id": "t1", "dm_open": True,
                  "scopes": H.CONNECT_SCOPES}
    assert (d / "token").read_text().strip() == "tok-claude-1"
    assert (d / "token").stat().st_mode & 0o777 == 0o600 and d.stat().st_mode & 0o777 == 0o700
    n = len(api.calls)
    H.connect_agent(v, state, api, "claude-desktop", d)
    assert api.calls[n:] == [("POST", "/auth/login"), ("GET", "/agents/c1/tokens")]   # nothing minted twice


def test_connect_again_after_a_disconnect_from_babelr_mints_a_new_token(tmp_path):
    # Babelr's Settings > AI apps revokes the token without touching the house's state or the
    # token file; the next connect has to notice, not hand the app a dead token.
    v = H.gather_config({}, env=ENV)
    state, api, d = {"server_id": "s1"}, ConnectBabelr(), tmp_path / "claude-desktop"
    H.connect_agent(v, state, api, "claude-desktop", d)
    api.revoked.add("t1")
    st = H.connect_agent(v, state, api, "claude-desktop", d)
    assert st["token_id"] == "t2" and (d / "token").read_text().strip() == "tok-claude-2"


def test_an_older_connect_gets_the_plans_scope_and_its_old_token_revoked(tmp_path):
    v = H.gather_config({}, env=ENV)
    d = tmp_path / "claude-desktop"
    d.mkdir()
    (d / "token").write_text("tok-old\n")
    state = {"server_id": "s1", "connect": {"claude-desktop": {
        "agent_id": "c1", "in_server": True, "token_id": "t0", "dm_open": True}}}   # no "scopes" yet
    api = ConnectBabelr([{"id": "c1", "preferredUsername": "claude"}])
    st = H.connect_agent(v, state, api, "claude-desktop", d)
    assert st["token_id"] == "t1" and st["scopes"] == H.CONNECT_SCOPES
    assert (d / "token").read_text().strip() == "tok-claude-1"
    assert api.calls.index(("POST", "/agents/c1/tokens")) < api.calls.index(("DELETE", "/agents/c1/tokens/t0"))
    n = len(api.calls)
    H.connect_agent(v, state, api, "claude-desktop", d)
    assert api.calls[n:] == [("POST", "/auth/login"), ("GET", "/agents/c1/tokens")]


def test_connect_reuses_an_existing_claude_account(tmp_path):
    v = H.gather_config({}, env=ENV)
    api = ConnectBabelr([{"id": "c1", "preferredUsername": "claude"}])
    H.connect_agent(v, {"server_id": "s1"}, api, "claude-desktop", tmp_path / "d")
    assert ("POST", "/agents") not in api.calls


def test_the_app_config_keeps_every_other_server_and_the_original(tmp_path):
    path = tmp_path / "Claude" / "claude_desktop_config.json"
    path.parent.mkdir()
    original = '{"mcpServers": {"files": {"command": "x"}}, "theme": "dark"}'
    path.write_text(original)
    H.add_to_app_config(path, "house", {"command": "babelr-mcp", "args": ["--stdio"]})
    cfg = __import__("json").loads(path.read_text())
    assert cfg["theme"] == "dark" and cfg["mcpServers"]["files"] == {"command": "x"}
    assert cfg["mcpServers"]["house"]["args"] == ["--stdio"]
    assert (path.parent / "claude_desktop_config.json.before-house").read_text() == original
    H.add_to_app_config(path, "house", {"command": "again"})   # the backup is the first original, kept
    assert (path.parent / "claude_desktop_config.json.before-house").read_text() == original
    assert H.remove_from_app_config(path, "house") is True
    cfg = __import__("json").loads(path.read_text())
    assert "house" not in cfg["mcpServers"] and "files" in cfg["mcpServers"]
    assert H.remove_from_app_config(path, "house") is False


def test_the_app_config_is_made_if_missing_and_never_overwritten_if_unreadable(tmp_path):
    path = tmp_path / "new" / "claude_desktop_config.json"
    H.add_to_app_config(path, "house", {"command": "c"})
    assert "house" in __import__("json").loads(path.read_text())["mcpServers"]
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    with pytest.raises(SystemExit, match="Nothing was changed"):
        H.add_to_app_config(bad, "house", {"command": "c"})
    assert bad.read_text() == "{not json"


def test_the_config_path_per_platform(tmp_path):
    home = tmp_path
    assert H.claude_desktop_config("darwin", home, {}) == \
        home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    assert H.claude_desktop_config("win32", home, {"APPDATA": "C:/AD"}) == \
        Path("C:/AD") / "Claude" / "claude_desktop_config.json"
    assert H.claude_desktop_config("linux", home, {}) == home / ".config" / "Claude" / "claude_desktop_config.json"


def test_the_entry_runs_the_local_mode_against_this_house(tmp_path):
    v = H.gather_config({}, env={**ENV, "HOUSE_BABELR_PORT": "3100"})
    e = H.mcp_entry(v, tmp_path / "venv", tmp_path / "d", platform="linux")
    assert e["command"].endswith("venv/bin/babelr-mcp") and e["args"] == ["--stdio"]
    assert e["env"]["BABELR_URL"] == "http://127.0.0.1:3100"
    assert "ANTHROPIC_API_KEY" not in e["env"] and "OWNER_PASSWORD" not in str(e)


def test_connect_refuses_a_babelr_without_the_local_mode(tmp_path):
    srv = tmp_path / "babelr" / "packages" / "mcp-server-py" / "babelr_mcp"
    srv.mkdir(parents=True)
    (srv / "server.py").write_text("build().run(transport='streamable-http')")
    with pytest.raises(SystemExit, match="./house update"):
        H.mcp_venv(src=tmp_path, venv=tmp_path / "v", run=lambda *a, **k: pytest.fail("ran"))


def test_a_venv_left_without_pip_is_made_again(tmp_path):
    # python3-venv missing: venv writes pyvenv.cfg, then fails at pip. After the person installs
    # the package, connect has to start over, not reuse the half-made venv.
    src, venv, made = tmp_path / "src", tmp_path / "v", []
    server = src / "babelr" / "packages" / "mcp-server-py" / "babelr_mcp" / "server.py"
    server.parent.mkdir(parents=True)
    server.write_text("--stdio")
    venv.mkdir()
    (venv / "pyvenv.cfg").write_text("home = /usr/bin\n")

    def run(cmd, **k):
        if cmd[1:3] == ["-m", "venv"]:
            made.append(cmd)
            assert not (venv / "pyvenv.cfg").exists()   # the half-made one is gone first
            (venv / "lib" / "python3" / "site-packages" / "pip").mkdir(parents=True)
            (venv / "pyvenv.cfg").write_text("")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    H.mcp_venv(src=src, venv=venv, run=run)
    assert len(made) == 1
    H.mcp_venv(src=src, venv=venv, run=run)
    assert len(made) == 1   # a whole venv is reused



def test_a_refused_key_is_forgotten_in_the_terminal_too(tmp_path, monkeypatch):
    # A stranger shouldn't have to find and edit house.env to fix a mistyped key.
    env = tmp_path / "house.env"
    H.write_env({"ANTHROPIC_API_KEY": "sk-ant-bad", "DAEMON_NAME": "Wren", "DAEMON_LABEL": "wren",
                 "OWNER_USERNAME": "sam", "BABELR_PORT": "3000", "VESSEL_PORT": "8000"}, env)
    real_read, real_write = H.read_env, H.write_env
    monkeypatch.delenv("HOUSE_UI", raising=False)
    monkeypatch.setattr(H, "read_env", lambda path=None: real_read(env))
    monkeypatch.setattr(H, "write_env", lambda values, path=None: real_write(values, env))
    monkeypatch.setattr(H, "machine_problems", lambda: [])
    monkeypatch.setattr(H, "port_problems", lambda values: [])
    monkeypatch.setattr(H, "check_api_key", lambda key: "refused")
    with pytest.raises(H.HouseError, match="run ./house up again and paste the right one"):
        H.cmd_up(None)
    assert "ANTHROPIC_API_KEY" not in env.read_text()
    assert "DAEMON_NAME=Wren" in env.read_text()


# ---------------------------------------------------------------- a local model

class _Resp:
    def __init__(self, body: bytes):
        self.body = body
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False
    def read(self):
        return self.body


def _ollama(models_by_url):
    """An opener: each base URL answers /api/tags with its models; unknown URLs don't answer."""
    import json as _json
    import urllib.error as _ue

    def opener(url, timeout=None):
        url = url if isinstance(url, str) else url.full_url
        for base, models in models_by_url.items():
            if url == base + "/api/tags":
                return _Resp(_json.dumps({"models": [{"name": m} for m in models]}).encode())
        raise _ue.URLError("refused")
    return opener


def test_local_instead_of_a_key_writes_the_vessels_local_mode(monkeypatch):
    monkeypatch.setattr(H, "ollama_models", lambda url, opener=None: ["llama3.2:3b", "qwen3:8b"])
    v = H.gather_config({}, env={**ENV, "ANTHROPIC_API_KEY": "", "HOUSE_LOCAL_MODEL": "qwen3:8b"})
    assert "ANTHROPIC_API_KEY" not in v
    assert v["LLM_LOCAL_MODEL"] == "qwen3:8b" and v["OLLAMA_ENABLED"] == "true"
    assert v["HOUSE_LOCAL_URL"] == "http://localhost:11434"
    assert v["OLLAMA_BASE_URL"] == "http://host.docker.internal:11434"
    assert H.gather_config(v, env={}) == v  # a second `up` asks nothing, keeps it local


def test_typing_local_at_the_key_question_asks_for_the_server_and_offers_a_model(monkeypatch):
    asked = []
    answers = {"Your Anthropic API key": "local", "Your Ollama server": "", "Which model": ""}

    def ask(prompt, default="", secret=False, talk=False):
        asked.append(prompt)
        got = next(a for p, a in answers.items() if prompt.startswith(p))
        return got or default
    monkeypatch.setattr(H, "ask", ask)
    monkeypatch.setattr(H, "say", lambda *a: None)
    monkeypatch.setattr(H, "ollama_models", lambda url, opener=None: ["llama3.2:3b", "qwen3:14b"])
    v = H.gather_config({}, env={k: x for k, x in ENV.items() if k != "ANTHROPIC_API_KEY"})
    assert v["LLM_LOCAL_MODEL"] == "qwen3:14b"  # the one the vessel's local mode was built on
    assert len(asked) == 3


def test_local_setup_says_what_is_wrong_in_plain_words():
    with pytest.raises(SystemExit, match="Is Ollama running"):
        H.choose_local_model({"HOUSE_LOCAL_URL": "http://localhost:11434"}, opener=_ollama({}))
    with pytest.raises(SystemExit, match="no models yet"):
        H.choose_local_model({"HOUSE_LOCAL_URL": "http://localhost:11434"},
                             opener=_ollama({"http://localhost:11434": []}))
    with pytest.raises(SystemExit, match="ollama pull qwen3:14b"):
        H.choose_local_model({"HOUSE_LOCAL_URL": "http://localhost:11434", "HOUSE_LOCAL_MODEL": "qwen3:14b"},
                             opener=_ollama({"http://localhost:11434": ["llama3.2:3b"]}))


def test_the_vessel_reaches_a_local_server_through_the_docker_host_name():
    assert H.vessel_side_url("http://127.0.0.1:11434") == "http://host.docker.internal:11434"
    assert H.vessel_side_url("http://localhost") == "http://host.docker.internal"
    assert H.vessel_side_url("http://gpu-box.lan:11434") == "http://gpu-box.lan:11434"
    assert H.pick_model(["mistral:7b", "llama3.1:8b-instruct-q8_0"]) == "llama3.1:8b-instruct-q8_0"
    assert H.pick_model(["mistral:7b"]) == "mistral:7b"


def test_a_model_a_container_cant_reach_is_caught_before_the_build():
    import types
    v = {"HOUSE_LOCAL_URL": "http://localhost:11434", "LLM_LOCAL_MODEL": "qwen3:8b",
         "OLLAMA_BASE_URL": "http://host.docker.internal:11434"}
    here = _ollama({"http://localhost:11434": ["qwen3:8b"]})
    asked = []

    def blocked(cmd, **kw):
        asked.append(cmd)
        return types.SimpleNamespace(returncode=1, stderr="URLError: timed out", stdout="")
    (why,) = H.local_problems(v, opener=here, run=blocked)
    assert "OLLAMA_HOST=0.0.0.0" in why and "ufw" in why
    probe = asked[0]
    assert probe[:3] == ["docker", "run", "--rm"] and "host.docker.internal:host-gateway" in probe
    assert H.VESSEL_BASE_IMAGE in probe and "http://host.docker.internal:11434/api/tags" in probe[-1]
    fine = lambda cmd, **kw: types.SimpleNamespace(returncode=0, stderr="", stdout="")
    assert H.local_problems(v, opener=here, run=fine) == []
    assert "any more" in H.local_problems({**v, "LLM_LOCAL_MODEL": "gone:1b"}, opener=here, run=fine)[0]
    # A server elsewhere on the network isn't probed from docker before the build.
    elsewhere = {**v, "HOUSE_LOCAL_URL": "http://gpu-box:11434", "OLLAMA_BASE_URL": "http://gpu-box:11434"}
    assert H.local_problems(elsewhere, opener=_ollama({"http://gpu-box:11434": ["qwen3:8b"]}),
                            run=lambda *a, **k: pytest.fail("probed")) == []


def test_a_crash_looping_vessel_is_named_not_waited_on(monkeypatch):
    import types
    import urllib.error as _ue
    monkeypatch.setattr(H, "say", lambda *a: None)
    monkeypatch.setattr(H.time, "sleep", lambda s: None)
    logs = ("INFO: starting\nRuntimeError: Startup validation failed: ANTHROPIC_API_KEY not set\n"
            "ERROR:    Application startup failed. Exiting.\n")

    def run(cmd, **kw):
        out = "restarting Restarting (3) 10 seconds ago" if "ps" in cmd else logs
        return types.SimpleNamespace(stdout=out, returncode=0)
    why = H.vessel_crashed({"HOUSE_PROJECT": "t"}, run=run)
    assert "ANTHROPIC_API_KEY not set" in why and "Application startup failed" in why

    def refuse(url, timeout=None):
        raise _ue.URLError("refused")
    with pytest.raises(SystemExit, match="keeps stopping"):
        H.wait_healthy("http://x/health", "the vessel", 600, opener=refuse, crashed=lambda: why)
    healthy = lambda cmd, **kw: types.SimpleNamespace(stdout="running Up 2 minutes (health: starting)")
    assert H.vessel_crashed({"HOUSE_PROJECT": "t"}, run=healthy) is None


def test_the_reachability_probe_uses_the_vessels_own_base_image():
    first = next(l for l in (H.HERE / "vessel.Dockerfile").read_text().splitlines() if l.startswith("FROM"))
    assert first.split()[1] == H.VESSEL_BASE_IMAGE
