"""Tests for myfilms.py. Unit (pure helpers, mocked ffmpeg), smoke (CLI runs) and integration (real ffmpeg on a
generated video; skipped when ffmpeg is missing). Run: python -m pytest film-history/tools -n 20"""
import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import myfilms as mf  # noqa: E402

PAGE = '<script>const eras = [\n  { year: "1878", x: 1 },\n  { year: "1939", x: 2 },\n  { year: "2002", scene: "d" },\n  { year: "2008", scene: "imax", hold: 1 },\n  { year: "2019", scene: "volume" },\n  { year: "2025", scene: "phones", hold: 9 },\n];</script>'


@pytest.fixture
def root(tmp_path):
    (tmp_path / "frames").mkdir()
    (tmp_path / "index.html").write_text(PAGE, encoding="utf-8")
    return tmp_path


# ---------- unit ----------

def test_eras_in_page():
    assert mf.eras_in_page(PAGE) == ["1878", "1939", "2002", "2008", "2019", "2025"]


def test_video_eras_imax_volume_and_phones():
    assert mf.video_eras(PAGE) == ["2008", "2019", "2025"]


def test_era_scene():
    assert [mf.era_scene(PAGE, e) for e in ("1878", "2002", "2025", "1999")] == ["", "d", "phones", ""]
    assert mf.era_scene('{ year: "2019", scene: "volume" }{ year: "201", scene: "x" }', "201") == "x"


def test_rig_times_even_and_centred():
    assert mf.rig_times(10.0, 4) == [1.25, 3.75, 6.25, 8.75]
    assert len(mf.rig_times(11.96)) == mf.RIG_STILLS == 20 and mf.rig_times(12.0)[0] == .3 and mf.rig_times(12.0)[-1] == 11.7


def test_video_filter_never_upscales():
    assert mf.video_filter(1280) == "scale='min(1280,iw)':-2,setsar=1"


def test_set_entry_video_replaces():
    m = mf.set_entry({}, "2008", "video", "frames/mine/a.mp4")
    m = mf.set_entry(m, "2008", "video", "frames/mine/b.mp4")
    assert m == {"2008": {"video": "frames/mine/b.mp4"}}


def test_strip_filter_parts():
    f = mf.strip_filter(24, 3)
    assert f.startswith("mpdecimate,")
    assert "not(mod(n\\,3))" in f and "tile=24x1" in f
    assert "scale=194:138" in f and "crop=194:138" in f and "pad=200:138:0:0:0x0b0906" in f
    assert mf.strip_filter(5, 1, "crop=10:10:0:0").startswith("crop=10:10:0:0,mpdecimate")


def test_shots_split_at_cuts_and_skip_dark_and_short():
    # frames 0-9 bright, cut, 10-14 bright (short), cut, 15-29 dark
    bright = [100] * 15 + [5] * 15
    d1 = [1] * 29
    d1[9] = 50; d1[14] = 50
    assert list(mf.shots(d1, bright, 24, 6)) == [(0, 10)]
    assert list(mf.shots(d1, bright, 24, 5)) == [(0, 10), (10, 15)]


def test_shots_keep_dim_but_not_dark():
    assert list(mf.shots([1] * 9, [30] * 10, 24, 5)) == [(0, 10)]
    assert list(mf.shots([1] * 9, [mf.DARK] * 10, 24, 5)) == [(0, 10)]
    assert list(mf.shots([1] * 9, [mf.DARK - 1] * 10, 24, 5)) == []


def test_shots_threshold_is_strict():
    assert list(mf.shots([mf.CUT] * 9, [100] * 10, 24, 10)) == [(0, 10)]


def test_best_shot_picks_most_motion():
    bright = [100] * 60
    d1 = [1] * 59
    d1[29] = 99                                   # cut between frame 29 and 30
    d3 = [2] * 30 + [9] * 27                      # second shot moves more
    t, length = mf.best_shot(d1, d3, bright, 10.0, 10)
    assert t == pytest.approx(3.2) and length == 26


def test_best_shot_ignores_frames_next_to_the_cut():
    # shot A's only motion sits in its first two frames (cut flash); shot B moves steadily: B must win
    bright = [100] * 40
    d1 = [1] * 39
    d1[19] = 99
    d3 = [90, 90] + [0] * 18 + [5] * 17
    assert mf.best_shot(d1, d3, bright, 10.0, 6)[0] == pytest.approx(2.2)


def test_best_shot_skips_a_tail_with_no_motion_samples():
    # last shot is 5 frames; d3 ends 3 before the clip, so nothing is left to score after trimming
    bright = [100] * 15
    d1 = [1] * 14
    d1[9] = 99
    assert mf.best_shot(d1, [1] * 12, bright, 10.0, 1) == (pytest.approx(0.2), 6)


def test_best_shot_none_when_too_short():
    assert mf.best_shot([1] * 9, [1] * 7, [100] * 10, 24, 20) is None


def test_pick_stride():
    motion = {1: 3, 2: 8, 3: 13, 4: 20}
    assert mf.pick_stride(motion, 200, 24) == 3       # smallest that reaches TARGET
    assert mf.pick_stride(motion, 60, 24) == 2        # 3*24 > 60, so the biggest that fits
    assert mf.pick_stride(motion, 72, 24) == 3        # exactly fits
    assert mf.pick_stride({1: 1}, 5, 24) == 1         # nothing fits: fall back to 1
    assert mf.pick_stride({1: 12, 2: 30}, 999, 24) == 1  # TARGET itself is enough


def test_real_tiles():
    assert mf.real_tiles([50, 60, 0, 0]) == 2
    assert mf.real_tiles([50, 60, 70]) == 3
    assert mf.real_tiles([0, 0]) == 1
    assert mf.real_tiles([50, 1.9]) == 1 and mf.real_tiles([50, 2.0]) == 2


def test_set_entry_films_replace_same_id_and_images_dedupe():
    m = mf.set_entry({}, "1939", "films", ["oz", 24])
    m = mf.set_entry(m, "1939", "films", ["gwtw", 20])
    m = mf.set_entry(m, "1939", "films", ["oz", 18])
    assert m["1939"]["films"] == [["gwtw", 20], ["oz", 18]]
    m = mf.set_entry(m, "2002", "images", "frames/mine/a.jpg")
    m = mf.set_entry(m, "2002", "images", "frames/mine/a.jpg")
    assert m["2002"]["images"] == ["frames/mine/a.jpg"]


def test_safe_id():
    assert mf.safe_id("The Wizard of Oz!") == "the-wizard-of-oz"
    with pytest.raises(ValueError):
        mf.safe_id("!!!")


def test_load_save_roundtrip(root):
    assert mf.load(root) == {}
    mf.save(root, {"1939": {"films": [["oz", 24]]}})
    assert json.loads((root / "frames" / "mine.json").read_text()) == {"1939": {"films": [["oz", 24]]}}


def test_check_era_rejects_unknown(root):
    mf.check_era(root, "1939")
    with pytest.raises(SystemExit):
        mf.check_era(root, "1940")


def test_cmd_strip_mocked_uses_found_shot(root, monkeypatch):
    calls = {}
    monkeypatch.setattr(mf, "probe", lambda v: (24.0, 600.0))
    monkeypatch.setattr(mf, "scan", lambda v, s, l: (24.0, [1], [1], [100]))
    monkeypatch.setattr(mf, "best_shot", lambda *a: (10.0, 240))
    monkeypatch.setattr(mf, "step_motion", lambda v, s, l, fps, c: ({1: 2, 2: 14}, 240))
    def fake_build(video, out, start, n, stride, crop):
        calls.update(start=start, n=n, stride=stride); out.write_bytes(b"x"); return 22
    monkeypatch.setattr(mf, "build_strip", fake_build)
    a = SimpleNamespace(video="v.mp4", era="1939", id="Oz", start=None, frames=24, stride=None, crop="",
                        scan_from=5.0, scan_length=0)
    mf.cmd_strip(a, root)
    assert calls == {"start": 15.0, "n": 24, "stride": 2}
    assert mf.load(root) == {"1939": {"films": [["oz", 22]]}}


@pytest.mark.parametrize("ident", ["horse", "roundhay", "sneeze", "dickson", "lumiere", "train", "moon", "robbery",
                                   "willie", "kid", "general", "jazz", "nosferatu", "mine"])
def test_cmd_strip_rejects_builtin_id(root, monkeypatch, ident):
    monkeypatch.setattr(mf, "probe", lambda v: (24.0, 600.0))
    a = SimpleNamespace(video="v.mp4", era="1939", id=ident, start=1.0, frames=24, stride=2, crop="",
                        scan_from=0, scan_length=0)
    with pytest.raises(SystemExit):
        mf.cmd_strip(a, root)


def test_cmd_strip_no_shot_exits(root, monkeypatch):
    monkeypatch.setattr(mf, "probe", lambda v: (24.0, 600.0))
    monkeypatch.setattr(mf, "scan", lambda v, s, l: (24.0, [], [], []))
    a = SimpleNamespace(video="v.mp4", era="1939", id="oz", start=None, frames=24, stride=None, crop="",
                        scan_from=0, scan_length=0)
    with pytest.raises(SystemExit):
        mf.cmd_strip(a, root)


def test_cmd_clear_removes_files_and_entry(root):
    (root / "frames" / "oz.webp").write_bytes(b"x")
    (root / "frames" / "mine").mkdir()
    (root / "frames" / "mine" / "a.jpg").write_bytes(b"x")
    mf.save(root, {"1939": {"films": [["oz", 24]], "images": ["frames/mine/a.jpg"]}, "2002": {"images": []}})
    mf.cmd_clear(SimpleNamespace(era="1939"), root)
    assert not (root / "frames" / "oz.webp").exists() and not (root / "frames" / "mine" / "a.jpg").exists()
    assert mf.load(root) == {"2002": {"images": []}}


def test_cmd_clear_removes_video(root):
    (root / "frames" / "mine").mkdir()
    for f in ("c.mp4", "c.jpg"):
        (root / "frames" / "mine" / f).write_bytes(b"x")
    mf.save(root, {"2008": {"video": "frames/mine/c.mp4", "images": ["frames/mine/c.jpg"]}})
    mf.cmd_clear(SimpleNamespace(era="2008"), root)
    assert list((root / "frames" / "mine").iterdir()) == [] and mf.load(root) == {}


def test_cmd_video_rejects_non_imax_era(root):
    with pytest.raises(SystemExit):
        mf.cmd_video(SimpleNamespace(video="v.mp4", era="2002", id=None, start=0, seconds=12, width=1280), root)


def test_cmd_video_mocked(root, monkeypatch):
    runs = []
    monkeypatch.setattr(mf, "probe", lambda v: (24.0, 5.0))

    def fake_run(cmd, check):
        runs.append(cmd)
        Path(cmd[-1]).write_bytes(b"x")
    monkeypatch.setattr(mf.subprocess, "run", fake_run)
    (root / "frames" / "mine").mkdir()
    (root / "frames" / "mine" / "old.mp4").write_bytes(b"x")
    mf.save(root, {"2008": {"video": "frames/mine/old.mp4"}})
    mf.cmd_video(SimpleNamespace(video="D:/x/My Clip.mp4", era="2008", id=None, start=1.0, seconds=12, width=640), root)
    enc, pos = runs
    assert enc[enc.index("-ss") + 1] == "1.0" and enc[enc.index("-t") + 1] == "4.0"
    assert enc[enc.index("-vf") + 1] == mf.video_filter(640) and "-an" in enc
    assert pos[pos.index("-ss") + 1] == "2.0" and pos[-1].endswith("my-clip.jpg")
    assert not (root / "frames" / "mine" / "old.mp4").exists()
    assert mf.load(root) == {"2008": {"video": "frames/mine/my-clip.mp4", "images": ["frames/mine/my-clip.jpg"]}}


def test_cmd_video_same_id_keeps_file(root, monkeypatch):
    monkeypatch.setattr(mf, "probe", lambda v: (24.0, 5.0))
    monkeypatch.setattr(mf.subprocess, "run", lambda cmd, check: Path(cmd[-1]).write_bytes(b"x"))
    a = SimpleNamespace(video="c.mp4", era="2008", id="c", start=0, seconds=12, width=1280)
    mf.cmd_video(a, root)
    mf.cmd_video(a, root)
    assert (root / "frames" / "mine" / "c.mp4").exists()


def test_cmd_video_phone_rig_saves_twenty_stills(root, monkeypatch, capsys):
    runs = []
    monkeypatch.setattr(mf, "probe", lambda v: (25.0, 12.0))
    monkeypatch.setattr(mf.subprocess, "run", lambda cmd, check: (runs.append(cmd), Path(cmd[-1]).write_bytes(b"x")))
    (root / "frames" / "mine").mkdir()
    for f in ("old.jpg", "old.mp4"):
        (root / "frames" / "mine" / f).write_bytes(b"x")
    mf.save(root, {"2025": {"video": "frames/mine/old.mp4", "images": ["frames/mine/old.jpg"]}})
    mf.cmd_video(SimpleNamespace(video="r.mp4", era="2025", id="rig", start=0, seconds=12, width=540), root)
    enc, stills = runs[0], runs[1:]
    assert enc[-1].endswith("rig.mp4") and len(stills) == 20
    assert [c[c.index("-ss") + 1] for c in stills] == [str(t) for t in mf.rig_times(12.0)]
    assert all(c[c.index("-i") + 1].endswith("rig.mp4") and c[c.index("-vf") + 1] == mf.video_filter(270) for c in stills)
    want = [f"frames/mine/rig-{i:02d}.jpg" for i in range(1, 21)]
    assert [Path(c[-1]).relative_to(root).as_posix() for c in stills] == want
    assert mf.load(root) == {"2025": {"video": "frames/mine/rig.mp4", "images": want}}
    assert sorted(f.name for f in (root / "frames" / "mine").iterdir()) == sorted(["rig.mp4"] + [Path(w).name for w in want])
    assert "20 stills" in capsys.readouterr().out


def test_cmd_video_phone_rig_rerun_keeps_its_stills(root, monkeypatch):
    monkeypatch.setattr(mf, "probe", lambda v: (25.0, 12.0))
    monkeypatch.setattr(mf.subprocess, "run", lambda cmd, check: Path(cmd[-1]).write_bytes(b"x"))
    a = SimpleNamespace(video="r.mp4", era="2025", id="rig", start=0, seconds=12, width=540)
    mf.cmd_video(a, root)
    mf.cmd_video(a, root)
    assert len(list((root / "frames" / "mine").glob("rig-*.jpg"))) == 20 and len(mf.load(root)["2025"]["images"]) == 20


def test_cmd_video_caps_length(root, monkeypatch):
    runs = []
    monkeypatch.setattr(mf, "probe", lambda v: (24.0, 600.0))
    monkeypatch.setattr(mf.subprocess, "run", lambda cmd, check: (runs.append(cmd), Path(cmd[-1]).write_bytes(b"x")))
    mf.cmd_video(SimpleNamespace(video="c.mp4", era="2008", id="c", start=0, seconds=12, width=1280), root)
    assert runs[0][runs[0].index("-t") + 1] == "12"


def test_cmd_list(root, capsys):
    mf.save(root, {"1939": {"films": [["oz", 24]]}, "2008": {"video": "frames/mine/c.mp4"}})
    mf.cmd_list(None, root)
    out = capsys.readouterr().out.splitlines()
    assert "clip frames/mine/c.mp4" in out[3]
    assert out[0].startswith("1878") and "(built-in)" in out[0]
    assert "strip oz (24 frames)" in out[1]


def test_cmd_still_resizes_and_records(root, tmp_path):
    from PIL import Image
    src = tmp_path / "Big Pic.png"
    Image.new("RGB", (3200, 1000), (200, 10, 10)).save(src)
    mf.cmd_still(SimpleNamespace(image=str(src), era="2002", id=None), root)
    out = root / "frames" / "mine" / "big-pic.jpg"
    assert Image.open(out).size == (1600, 500)
    assert mf.load(root) == {"2002": {"images": ["frames/mine/big-pic.jpg"]}}


# ---------- smoke ----------

def test_cli_help_runs():
    r = subprocess.run([sys.executable, str(Path(mf.__file__)), "--help"], capture_output=True, text=True)
    assert r.returncode == 0 and "strip" in r.stdout


def test_main_list_on_real_page(capsys):
    mf.main(["list"])
    assert "1939" in capsys.readouterr().out


# ---------- integration (real ffmpeg) ----------

@pytest.fixture(scope="session")
def ffmpeg_available():
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        pytest.skip("ffmpeg not on PATH")


@pytest.fixture(scope="session")
def two_shot_video(tmp_path_factory, ffmpeg_available):
    """6 s still grey card, then a hard cut to 6 s of a moving test pattern: the moving shot must win."""
    d = tmp_path_factory.mktemp("vid")
    out = d / "two shots.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y",
                    "-f", "lavfi", "-i", "color=c=0x808080:s=320x240:r=24:d=6",
                    "-f", "lavfi", "-i", "testsrc2=s=320x240:r=24:d=6",
                    "-filter_complex", "[0][1]concat=n=2:v=1[v]", "-map", "[v]", "-pix_fmt", "yuv420p", str(out)],
                   check=True)
    return out


def test_integration_strip_end_to_end(root, two_shot_video):
    from PIL import Image
    mf.main(["strip", str(two_shot_video), "--era", "1939", "--id", "test oz", "--frames", "12"], root=root)
    out = root / "frames" / "test-oz.webp"
    im = Image.open(out)
    films = mf.load(root)["1939"]["films"]
    assert films[0][0] == "test-oz" and im.size == (films[0][1] * 200, 138) and films[0][1] >= 10


def test_integration_scan_finds_the_moving_shot(two_shot_video):
    fps, d1, d3, bright = mf.scan(two_shot_video, progress=False)
    t, length = mf.best_shot(d1, d3, bright, fps, 24)
    assert fps == pytest.approx(24) and 5.9 < t < 6.5 and length > 100


def test_integration_video_end_to_end(root, two_shot_video):
    from PIL import Image
    mf.main(["video", str(two_shot_video), "--era", "2008", "--start", "6", "--seconds", "3", "--width", "160"], root=root)
    clip = root / "frames" / "mine" / "two-shots.mp4"
    fps, dur = mf.probe(clip)
    assert abs(dur - 3) < .2 and Image.open(clip.with_suffix(".jpg")).size == (160, 120)
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(clip)],
                       capture_output=True, text=True)
    assert r.stdout.split() == ["video"]
    mf.main(["clear", "--era", "2008"], root=root)
    assert not any((root / "frames" / "mine").iterdir())


def test_integration_phone_rig_stills_end_to_end(root, two_shot_video):
    from PIL import Image
    mf.main(["video", str(two_shot_video), "--era", "2025", "--id", "rig", "--start", "6", "--seconds", "4"], root=root)
    images = mf.load(root)["2025"]["images"]
    assert len(images) == 20 and not (root / "frames" / "mine" / "rig.jpg").exists()
    pics = [Image.open(root / rel).convert("L") for rel in images]
    assert all(p.size == (270, 202) for p in pics)                  # 320x240 scaled to the 270 px rig width
    assert len({p.tobytes() for p in pics}) == 20                   # each still is a different moment of the moving shot
    mf.main(["clear", "--era", "2025"], root=root)
    assert not any((root / "frames" / "mine").iterdir())


def test_integration_build_strip_trims_black_padding(tmp_path, two_shot_video):
    from PIL import Image
    out = tmp_path / "s.webp"
    n = mf.build_strip(two_shot_video, out, 11.0, 24, 2)     # only ~1 s (24 frames) left: about 12 real tiles
    assert 8 <= n < 24 and Image.open(out).width == n * 200
