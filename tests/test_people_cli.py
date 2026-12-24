"""house people: the house PeopleDex in one line (Kohl, 2026-12-24: a new twitter handle without
an hour's debate). Synthetic people.json in tmp_path only."""
import importlib.machinery
import importlib.util
import json
from pathlib import Path

import pytest

_path = str(Path(__file__).resolve().parent.parent / "house")
_loader = importlib.machinery.SourceFileLoader("house_cli_people", _path)
_spec = importlib.util.spec_from_loader("house_cli_people", _loader)
H = importlib.util.module_from_spec(_spec)
_loader.exec_module(H)


@pytest.fixture
def shared(tmp_path, monkeypatch):
    monkeypatch.setenv("HOUSE_SHARED_DIR", str(tmp_path))
    (tmp_path / "people.json").write_text(json.dumps({"rowan": {"name": "Rowan", "babelr": ["rwn"],
                                                                 "socials": {"x": "@OldX"}}}))
    return tmp_path


def _people(shared):
    return json.loads((shared / "people.json").read_text())


def test_a_new_handle_is_one_line_and_logged(shared, capsys):
    H.main(["people", "set", "rowan", "x", "@NewX", "--by", "daedalus", "--source", "[c:2026-12-24:dm:rwn]"])
    assert _people(shared)["rowan"]["socials"]["x"] == "@NewX"
    log = [json.loads(l) for l in (shared / "people.log.jsonl").read_text().splitlines()]
    assert log == [{**log[0], "by": "daedalus", "op": "set", "who": "rowan", "field": "x", "old": "@OldX",
                    "new": "@NewX", "source": "[c:2026-12-24:dm:rwn]"}]
    assert "next turn" in capsys.readouterr().out


def test_lists_add_and_remove(shared):
    H.main(["people", "add", "rowan", "babelr", "@rwn2"])
    H.main(["people", "add", "rowan", "also", "Rowan Vale"])
    assert _people(shared)["rowan"]["babelr"] == ["rwn", "rwn2"]
    H.main(["people", "remove", "rowan", "babelr", "rwn2"])
    H.main(["people", "remove", "rowan", "x"])
    p = _people(shared)["rowan"]
    assert p["babelr"] == ["rwn"] and "socials" not in p and p["also"] == ["Rowan Vale"]


def test_a_new_person_starts_with_a_name(shared):
    with pytest.raises(SystemExit, match="Start them with"):
        H.main(["people", "set", "ash", "pronouns", "she/her"])
    H.main(["people", "set", "ash", "name", "Ash"])
    H.main(["people", "set", "ash", "kind", "daemon"])
    assert _people(shared)["ash"] == {"name": "Ash", "kind": "daemon"}
    with pytest.raises(SystemExit, match="needs a name"):
        H.main(["people", "remove", "ash", "name"])


def test_show(shared, capsys):
    H.main(["people", "show"])
    out = capsys.readouterr().out
    assert "rowan: Rowan" in out and "x: @OldX" in out and "babelr: rwn" in out


def test_a_broken_file_is_left_alone(shared):
    (shared / "people.json").write_text("{nope")
    with pytest.raises(SystemExit, match="isn't valid JSON"):
        H.main(["people", "set", "rowan", "x", "@y"])
    assert (shared / "people.json").read_text() == "{nope"
