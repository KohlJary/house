# SPDX-License-Identifier: MIT
import json
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
pytest.importorskip("pyte")
pytest.importorskip("PIL")
import readme_gif as rg  # noqa: E402


def test_squeeze_caps_long_waits_and_keeps_order():
    evs = [[0.5, "o", "a"], [0.7, "i", "x"], [60.0, "o", "b"], [60.2, "o", "c"]]
    got = rg.squeeze(evs, max_gap=1.0, speed=1.0)
    assert [d for _, d in got] == ["a", "b", "c"]          # input events dropped, nothing reordered
    assert got[1][0] - got[0][0] == pytest.approx(1.0)     # the minute's wait cut to the cap
    assert got[2][0] - got[1][0] == pytest.approx(0.2)     # short gaps kept as they were


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_render_makes_a_gif(tmp_path):
    cast = tmp_path / "t.cast"
    cast.write_text(json.dumps({"version": 2, "width": 40, "height": 6}) + "\n"
                    + json.dumps([0.1, "o", "$ ./house up\r\n"]) + "\n"
                    + json.dumps([0.4, "o", "\x1b[1mthem:\x1b[0m hello\r\n"]) + "\n")
    out = tmp_path / "t.gif"
    rg.render(str(cast), str(out), hold=0.5)
    assert out.read_bytes()[:6] in (b"GIF89a", b"GIF87a")
