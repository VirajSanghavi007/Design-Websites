"""Put your own footage into "A Short History of Film".

The page shows built-in public-domain film strips for 1878-1928 and Wikipedia stills for the later eras.
This tool lets you replace any era with your own material, from a video or pictures you have:

  strip  make a film strip from a video: picks one shot with lots of movement (or the one you name), keeps
         every k-th frame so each frame is a visible step of the motion, and saves frames/<id>.webp
  still  add a picture (for an era's strips, or for the modern scenes from 2002 on)
  video  play a clip of yours, looping, in the 2008 IMAX scene (it keeps running as the frame grows to IMAX)
         or across the 2019 LED volume wall. For the 2025 phone rig it also saves 20 evenly spaced stills, one per phone:
         the rig's monitor shows still k while phone k is lit during the bullet-time orbit
  clear  remove your material from an era (the page goes back to its built-in choice)
  list   show the eras and what you have set

Everything you add is recorded in frames/mine.json, which the page reads. Examples (run from film-history/):

  python tools/myfilms.py strip "D:/Movies/oz.mp4" --era 1939 --id oz
  python tools/myfilms.py strip "D:/Movies/oz.mp4" --era 1939 --id oz2 --start 3605.5 --stride 3
  python tools/myfilms.py still "D:/Pictures/attack-of-the-clones.jpg" --era 2002
  python tools/myfilms.py video "D:/Movies/clip.mp4" --era 2008
  python tools/myfilms.py clear --era 1939

Needs ffmpeg and ffprobe on PATH, plus numpy and Pillow.
Note: this site is public. Only publish footage you have the right to share.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent      # film-history/
TILE_W, PIC_W, TILE_H = 200, 194, 138              # each frame is 194 px of picture plus a 6 px dark gutter
SCAN_W, SCAN_H = 64, 46                            # tiny grey frames for finding shots
CUT = 32         # mean grey change between two frames above this = a cut
TARGET = 12      # mean grey change wanted between neighbouring tiles
DARK = 25        # skip shots darker than this (fades, black)
RIG_STILLS, RIG_W = 20, 270                        # the 2025 phone rig: one still per phone, at most 270 px wide


# ---------- pure helpers (unit tested) ----------

def eras_in_page(html: str) -> list[str]:
    """The era years in index.html, in order."""
    return re.findall(r'\{ year: "([^"]+)"', html)


def strip_filter(n: int, stride: int, crop: str = "") -> str:
    """ffmpeg filter: drop duplicate frames, keep every stride-th, fit 194x138, add the gutter, tile n in one row."""
    return (f"{crop + ',' if crop else ''}mpdecimate,setpts=N/FRAME_RATE/TB,select='not(mod(n\\,{stride}))',"
            f"scale={PIC_W}:{TILE_H}:force_original_aspect_ratio=increase:flags=lanczos,crop={PIC_W}:{TILE_H},"
            f"pad={TILE_W}:{TILE_H}:0:0:0x0b0906,setsar=1,tile={n}x1")


def shots(d1, bright, fps: float, min_len: int):
    """Split a film into shots at cuts. d1[i] = change from frame i to i+1. Yields (start, end) frame indexes of
    shots at least min_len long that are not dark."""
    cuts = [0] + [i + 1 for i, x in enumerate(d1) if x > CUT] + [len(bright)]
    for s, e in zip(cuts, cuts[1:]):
        if e - s >= min_len and sum(bright[s:e]) / (e - s) >= DARK:
            yield s, e


def best_shot(d1, d3, bright, fps: float, need: int):
    """Start time (s) and length (frames) of the shot with the most movement that has at least `need` frames.
    d3[i] = change from frame i to i+3 (a steadier measure of motion than d1). None if no shot is long enough."""
    best = None
    for s, e in shots(d1, bright, fps, need + 4):
        a, b = s + 2, min(e - 2, len(d3))            # ignore the frames next to the cut
        if b <= a:
            continue
        m = sum(d3[a:b]) / (b - a)
        if best is None or m > best[0]:
            best = (m, s, e)
    return None if best is None else ((best[1] + 2) / fps, best[2] - best[1] - 4)


def pick_stride(step_motion: dict[int, float], length: int, n: int) -> int:
    """Smallest stride whose neighbouring frames differ by TARGET, as long as n frames still fit in the shot."""
    fits = [k for k in sorted(step_motion) if k * n <= length] or [1]
    return next((k for k in fits if step_motion[k] >= TARGET), fits[-1])


def real_tiles(tile_brightness: list[float]) -> int:
    """ffmpeg's tile filter pads a short run with black tiles at the end: count the tiles before them."""
    n = len(tile_brightness)
    while n > 1 and tile_brightness[n - 1] < 2:
        n -= 1
    return n


def set_entry(manifest: dict, era: str, kind: str, value) -> dict:
    """Add a film ([id, n]) or an image (path) to an era. A film with the same id is replaced."""
    entry = manifest.setdefault(era, {})
    if kind == "video":
        entry[kind] = value
        return manifest
    items = entry.setdefault(kind, [])
    if kind == "films":
        items[:] = [f for f in items if f[0] != value[0]]
    elif value in items:
        return manifest
    items.append(value)
    return manifest


def video_eras(html: str) -> list[str]:
    """Eras whose scene can play a clip: the IMAX scene, the LED volume and the phone rig."""
    return re.findall(r'\{ year: "([^"]+)", scene: "(?:imax|volume|phones)"', html)


def era_scene(html: str, era: str) -> str:
    """The scene name of an era ("" for the film-strip eras)."""
    m = re.search(r'\{ year: "' + re.escape(era) + r'"(?:, scene: "([^"]+)")?', html)
    return (m.group(1) or "") if m else ""


def rig_times(length: float, n: int = RIG_STILLS) -> list[float]:
    """n evenly spaced moments of a clip, each in the middle of its own 1/n of it."""
    return [round((i + .5) * length / n, 3) for i in range(n)]


def video_filter(width: int) -> str:
    """Scale to at most `width` px wide (never up), even sizes for h264."""
    return f"scale='min({width},iw)':-2,setsar=1"


def safe_id(s: str) -> str:
    s = re.sub(r"[^a-z0-9_-]+", "-", s.lower()).strip("-")
    if not s:
        raise ValueError("id must contain letters or digits")
    return s


# ---------- ffmpeg ----------

def probe(video: Path) -> tuple[float, float]:
    """(fps, duration seconds) of a video."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=r_frame_rate:format=duration", "-of", "json", str(video)],
                         capture_output=True, text=True, check=True).stdout
    j = json.loads(out)
    a, b = map(float, j["streams"][0]["r_frame_rate"].split("/"))
    return a / b, float(j["format"].get("duration") or 0)


def scan(video: Path, start: float = 0, length: float = 0, progress: bool = True):
    """Decode at 64x46 grey, streaming. Returns per-frame (d1, d3, brightness) lists."""
    import numpy as np
    fps, dur = probe(video)
    span = length or max(dur - start, 1)
    cmd = ["ffmpeg", "-v", "error", "-ss", str(start), *(["-t", str(length)] if length else []), "-i", str(video),
           "-an", "-sn", "-vf", f"scale={SCAN_W}:{SCAN_H}:flags=fast_bilinear,format=gray", "-f", "rawvideo", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    size, total = SCAN_W * SCAN_H, int(span * fps)
    d1, d3, bright, back = [], [], [], []
    t0, step, nxt = time.time(), max(total // 20, 1), 0
    while True:
        buf = p.stdout.read(size)
        if len(buf) < size:
            break
        f = np.frombuffer(buf, np.uint8).astype(np.int16)
        bright.append(float(f.mean()))
        if back:
            d1.append(float(np.abs(f - back[-1]).mean()))
        if len(back) == 3:
            d3.append(float(np.abs(f - back[0]).mean()))
            back.pop(0)
        back.append(f)
        k = len(bright)
        if progress and k >= nxt and total:
            el = time.time() - t0
            eta = el / k * (total - k) if k else 0
            print(f"  scanning {k}/{total} ({100 * k // total}%) - {el:.0f}s elapsed, eta {eta:.0f}s", flush=True)
            nxt += step
    p.wait()
    return fps, d1, d3, bright


def step_motion(video: Path, start: float, frames: int, fps: float, crop: str = "") -> tuple[dict[int, float], int]:
    """Mean change between frames k apart (k = 1..8) inside one shot, after dropping duplicate frames."""
    import numpy as np
    cmd = ["ffmpeg", "-v", "error", "-ss", str(start), "-t", str(frames / fps), "-i", str(video), "-an", "-sn", "-vf",
           f"{crop + ',' if crop else ''}mpdecimate,scale={SCAN_W}:{SCAN_H},format=gray", "-f", "rawvideo", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    a = np.frombuffer(raw, np.uint8)
    a = a[: a.size // (SCAN_W * SCAN_H) * SCAN_W * SCAN_H].reshape(-1, SCAN_H, SCAN_W).astype(np.int16)
    return {k: float(np.abs(a[k:] - a[:-k]).mean()) for k in range(1, 9) if len(a) > k}, len(a)


def build_strip(video: Path, out: Path, start: float, n: int, stride: int, crop: str = "", quality: int = 58) -> int:
    """Write the sprite; returns how many real frames it holds (trailing black padding is cut off)."""
    from PIL import Image, ImageStat
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(start), "-i", str(video), "-an", "-sn",
                    "-vf", strip_filter(n, stride, crop), "-frames:v", "1", "-c:v", "libwebp",
                    "-quality", str(quality), "-compression_level", "6", str(out)], check=True)
    im = Image.open(out).convert("RGB")
    k = real_tiles([ImageStat.Stat(im.crop((i * TILE_W, 0, i * TILE_W + PIC_W, TILE_H)).convert("L")).mean[0]
                    for i in range(im.width // TILE_W)])
    if k < im.width // TILE_W:
        im.crop((0, 0, k * TILE_W, TILE_H)).save(out, quality=quality, method=6)
    return k


# ---------- commands ----------

def load(root: Path) -> dict:
    p = root / "frames" / "mine.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def save(root: Path, m: dict) -> None:
    (root / "frames" / "mine.json").write_text(json.dumps(m, indent=2) + "\n", encoding="utf-8")


def check_era(root: Path, era: str) -> None:
    eras = eras_in_page((root / "index.html").read_text(encoding="utf-8"))
    if era not in eras:
        sys.exit(f"unknown era {era!r}; eras are: {', '.join(eras)}")


def cmd_strip(a, root: Path) -> None:
    check_era(root, a.era)
    video, ident = Path(a.video), safe_id(a.id)
    if ident in {"horse", "roundhay", "sneeze", "dickson", "lumiere", "train", "moon", "robbery", "willie", "kid",
                 "general", "jazz", "nosferatu", "mine"}:
        sys.exit(f"id {ident!r} is taken by a built-in strip; pick another")
    fps, dur = probe(video)
    if a.start is None:
        print(f"Finding the shot with the most movement in {video.name} ({dur / 60:.0f} min)...")
        fps, d1, d3, bright = scan(video, a.scan_from, a.scan_length)
        found = best_shot(d1, d3, bright, fps, a.frames * 2)
        if not found:
            sys.exit("no shot is long enough; give --start yourself or ask for fewer --frames")
        start, length = found[0] + a.scan_from, found[1]
        print(f"  best shot starts at {start:.1f}s and lasts {length / fps:.1f}s")
    else:
        start, length = a.start, int(fps * 30)
    motion, distinct = step_motion(video, start, length, fps, a.crop)
    stride = a.stride or pick_stride(motion, distinct, a.frames)
    out = root / "frames" / f"{ident}.webp"
    n = build_strip(video, out, start, a.frames, stride, a.crop)
    m = set_entry(load(root), a.era, "films", [ident, n])
    save(root, m)
    print(f"Saved frames/{ident}.webp: {n} frames, every {stride} frame(s) from {start:.1f}s, "
          f"{out.stat().st_size // 1024} KB. Era {a.era} now shows: {', '.join(f[0] for f in m[a.era]['films'])}")


def cmd_still(a, root: Path) -> None:
    from PIL import Image
    check_era(root, a.era)
    src = Path(a.image)
    ident = safe_id(a.id or src.stem)
    out = root / "frames" / "mine" / f"{ident}.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    im = Image.open(src).convert("RGB")
    if im.width > 1600:
        im = im.resize((1600, round(im.height * 1600 / im.width)), Image.LANCZOS)
    im.save(out, quality=85)
    rel = out.relative_to(root).as_posix()
    save(root, set_entry(load(root), a.era, "images", rel))
    print(f"Saved {rel} ({out.stat().st_size // 1024} KB) for era {a.era}")


def cmd_video(a, root: Path) -> None:
    html = (root / "index.html").read_text(encoding="utf-8")
    if a.era not in video_eras(html):
        sys.exit(f"era {a.era!r} cannot play a clip; use one of: {', '.join(video_eras(html))}")
    src = Path(a.video)
    ident = safe_id(a.id or src.stem)
    out = root / "frames" / "mine" / f"{ident}.mp4"
    poster = out.with_suffix(".jpg")
    out.parent.mkdir(parents=True, exist_ok=True)
    _, dur = probe(src)
    length = min(a.seconds, dur - a.start) if dur else a.seconds
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(a.start), "-i", str(src), "-t", str(length), "-an", "-sn",
                    "-vf", video_filter(a.width), "-c:v", "libx264", "-crf", "26", "-preset", "slow", "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart", str(out)], check=True)
    rig = era_scene(html, a.era) == "phones"
    if not rig:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(length / 2), "-i", str(out), "-frames:v", "1",
                        "-q:v", "3", str(poster)], check=True)
    stills = []
    for i, t in enumerate(rig_times(length) if rig else []):
        still = out.with_name(f"{ident}-{i + 1:02d}.jpg")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(t), "-i", str(out), "-frames:v", "1",
                        "-vf", video_filter(RIG_W), "-q:v", "4", str(still)], check=True)
        stills.append(still.relative_to(root).as_posix())
    m = load(root)
    old = m.get(a.era, {}).get("video")
    if old and old != out.relative_to(root).as_posix():
        (root / old).unlink(missing_ok=True)
    m = set_entry(m, a.era, "video", out.relative_to(root).as_posix())
    if rig:      # the rig's images are exactly its 20 stills, in phone order; earlier ones of other ids go
        for rel in m[a.era].get("images", []):
            if rel not in stills:
                (root / rel).unlink(missing_ok=True)
        m[a.era]["images"] = stills
        save(root, m)
    else:
        save(root, set_entry(m, a.era, "images", poster.relative_to(root).as_posix()))
    print(f"Saved frames/mine/{ident}.mp4 ({out.stat().st_size // 1024} KB, {length:.1f}s, no sound) and "
          + (f"{len(stills)} stills, one per phone," if rig else "its poster") + f" for era {a.era}")


def cmd_clear(a, root: Path) -> None:
    m = load(root)
    entry = m.pop(a.era, None)
    save(root, m)
    if not entry:
        print(f"era {a.era} had nothing of yours")
        return
    for ident, _ in entry.get("films", []):
        (root / "frames" / f"{ident}.webp").unlink(missing_ok=True)
    for rel in entry.get("images", []) + ([entry["video"]] if entry.get("video") else []):
        (root / rel).unlink(missing_ok=True)
    print(f"cleared era {a.era}; it shows its built-in material again")


def cmd_list(a, root: Path) -> None:
    m = load(root)
    for era in eras_in_page((root / "index.html").read_text(encoding="utf-8")):
        e = m.get(era, {})
        mine = [f"strip {f[0]} ({f[1]} frames)" for f in e.get("films", [])] + [f"still {i}" for i in e.get("images", [])]             + ([f"clip {e['video']}"] if e.get("video") else [])
        print(f"{era:6s} {'; '.join(mine) if mine else '(built-in)'}")


def main(argv=None, root: Path = ROOT) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("strip", help="make a film strip from a video")
    s.add_argument("video"); s.add_argument("--era", required=True); s.add_argument("--id", required=True)
    s.add_argument("--start", type=float, help="seconds; default: find the shot with the most movement")
    s.add_argument("--frames", type=int, default=24, help="frames in the strip (default 24)")
    s.add_argument("--stride", type=int, help="keep every k-th frame (default: enough for visible motion)")
    s.add_argument("--crop", default="", help="ffmpeg crop filter for the picture area, e.g. crop=1920:800:0:140")
    s.add_argument("--scan-from", type=float, default=0, help="only search from this second")
    s.add_argument("--scan-length", type=float, default=0, help="only search this many seconds")
    t = sub.add_parser("still", help="add a picture to an era")
    t.add_argument("image"); t.add_argument("--era", required=True); t.add_argument("--id")
    v = sub.add_parser("video", help="play a looping clip in the IMAX, LED volume or phone-rig scene")
    v.add_argument("video"); v.add_argument("--era", required=True); v.add_argument("--id")
    v.add_argument("--start", type=float, default=0, help="seconds into the clip to begin (default 0)")
    v.add_argument("--seconds", type=float, default=12, help="longest clip to keep (default 12)")
    v.add_argument("--width", type=int, default=1280, help="largest width in px (default 1280)")
    c = sub.add_parser("clear", help="remove your material from an era")
    c.add_argument("--era", required=True)
    sub.add_parser("list", help="show eras and your material")
    a = ap.parse_args(argv)
    {"strip": cmd_strip, "still": cmd_still, "video": cmd_video, "clear": cmd_clear, "list": cmd_list}[a.cmd](a, root)


if __name__ == "__main__":
    main()
