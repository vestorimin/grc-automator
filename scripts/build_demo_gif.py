"""Record the README hero GIF against a live GRC Automator instance.

Reuses the CDP driver from capture_screenshots.py. The tour drives the real UI
the way a user does: one full page load for the dashboard, then clicks on the
sidebar tabs and the ISO 27001 assessment row. (The app has no hashchange
listener — deep links only apply at page load — so clicking is the faithful
path.) Frames are captured during real page activity — Chart.js animations,
async table loads, status chips resolving — so the GIF shows the app actually
running, not a slideshow of settled states. Nothing is written to the server:
the tour only views existing demo data.

Near-duplicate consecutive frames are merged by summing their display times, so
the timeline stays honest while the file stays small. Assembly uses Pillow
(dev-machine tooling only; the app itself remains dependency-free).

Usage:
    python scripts/build_demo_gif.py
    python scripts/build_demo_gif.py --base https://host:8090 --width 960
"""
import argparse
import os
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

from capture_screenshots import (
    DEFAULT_BASE,
    DEFAULT_EDGE,
    REPO,
    BOOT_READY,
    capture,
    cleanup_temp_risk,
    launch,
    pick_iso_assessment,
    shutdown,
)

INTERVAL = 0.4          # target seconds between captured frames within a stop
MERGE_THRESHOLD = 1.2   # mean pixel diff (0-255) below which frames are merged
DEFAULT_WIDTH = 960     # output width; source viewport is 1440x900

SOA_READY = "!document.querySelector('#soa-panel').hidden"


def tab_click(name):
    return f"document.querySelector('.tab[data-tab=\"{name}\"]').click()"


ROW_CLICK_JS = (
    "(() => { const rows = [...document.querySelectorAll('#assessment-table tbody tr')];"
    "const row = rows.find((tr) => /27001/i.test(tr.textContent));"
    "if (!row) throw new Error('no ISO 27001 assessment row'); row.click(); })()"
)

SCROLL_SOA_JS = (
    "(() => { const el = document.querySelector('#soa-panel');"
    "window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - 64 }); })()"
)

# Each stop: name, list of (js, ready-expression-or-None) moves, dwell seconds.
TOUR = [
    ("assessments", [(tab_click("assessments"), None)], 2.0),
    ("frameworks", [(tab_click("frameworks"), None)], 2.0),
    ("risk", [(tab_click("risk"), None)], 2.5),
    ("soa", [
        (tab_click("assessments"), None),
        (ROW_CLICK_JS, SOA_READY),
        (SCROLL_SOA_JS, None),
    ], 2.5),
    ("calendar", [(tab_click("calendar"), None)], 2.0),
    ("policies", [(tab_click("policies"), None)], 2.0),
    ("incidents", [(tab_click("incidents"), None)], 2.0),
    ("tpsa", [(tab_click("tpsa"), None)], 2.0),
    ("chat", [(tab_click("chat"), None)], 2.0),
    ("servicenow", [(tab_click("servicenow"), None)], 2.5),
]


def mean_diff(a, b):
    stat = ImageStat.Stat(ImageChops.difference(a, b))
    return sum(stat.mean) / len(stat.mean)


def record_stop(cdp, outdir, seq, dwell):
    """Capture frames for one stop while the page is still doing its thing.

    Returns (paths, stamps, seq); stamps are capture-completion times so display
    durations reflect the real pacing rather than an idealised interval.
    """
    paths, stamps = [], []
    n = max(2, int(dwell / INTERVAL))
    for i in range(n):
        path = os.path.join(outdir, f"frame-{seq:03d}.png")
        capture(cdp, path)
        stamps.append(time.time())
        paths.append(path)
        seq += 1
        if i < n - 1:
            time.sleep(INTERVAL)
    return paths, stamps, seq


def main():
    ap = argparse.ArgumentParser(description="Record the README hero GIF.")
    ap.add_argument("--base", default=DEFAULT_BASE, help="instance URL (default: demo NAS)")
    ap.add_argument("--edge", default=DEFAULT_EDGE, help="Edge executable path")
    ap.add_argument("--port", type=int, default=9334, help="CDP debugging port")
    ap.add_argument("--out", default=str(REPO / "docs" / "screenshots" / "demo.gif"),
                    help="output GIF path")
    ap.add_argument("--width", type=int, default=DEFAULT_WIDTH, help="output width in px")
    args = ap.parse_args()

    if pick_iso_assessment(args.base) is None:
        raise SystemExit("no ISO/IEC 27001 assessment on the instance")

    frames_dir = tempfile.mkdtemp(prefix="grc-gif-")
    proc, profile, cdp = launch(args.edge, args.port)
    raw = []  # (path, stamp)
    try:
        # First stop: full page load of the dashboard (boot + chart animations).
        cdp.call("Page.navigate", {"url": args.base + "/#dashboard"})
        cdp.wait_true(BOOT_READY)
        paths, stamps, seq = record_stop(cdp, frames_dir, 0, 3.0)
        raw += list(zip(paths, stamps))
        print(f"recorded dashboard: {len(paths)} frames")

        for name, moves, dwell in TOUR:
            for js, ready in moves:
                cdp.evaluate(js)
                if ready:
                    cdp.wait_true(ready)
            paths, stamps, seq = record_stop(cdp, frames_dir, seq, dwell)
            raw += list(zip(paths, stamps))
            print(f"recorded {name}: {len(paths)} frames")
    finally:
        cleanup_temp_risk(args.base)
        shutdown(proc, profile)

    # Scale, derive honest display durations, merge near-duplicates.
    scale = args.width / 1440
    size = (args.width, round(900 * scale))
    imgs, times, sigs = [], [], []
    for i, (p, stamp) in enumerate(raw):
        img = Image.open(p).convert("RGB").resize(size, Image.LANCZOS)
        imgs.append(img)
        if i + 1 < len(raw):
            times.append(raw[i + 1][1] - stamp)
        else:
            times.append(INTERVAL)
        sigs.append(img.resize((96, 60)).convert("L"))

    kept = []  # (image, duration_seconds, signature)
    for img, t, s in zip(imgs, times, sigs):
        if kept and mean_diff(s, kept[-1][2]) < MERGE_THRESHOLD:
            kept[-1] = (kept[-1][0], kept[-1][1] + t, kept[-1][2])
        else:
            kept.append((img, t, s))

    # One palette from evenly spaced samples so every tab shares its colors.
    step = max(1, len(kept) // 8)
    samples = kept[::step][:8]
    montage = Image.new("RGB", (size[0] * len(samples), size[1]))
    for i, (img, _, _) in enumerate(samples):
        montage.paste(img, (i * size[0], 0))
    palette = montage.quantize(256)

    frames = [img.quantize(palette=palette, dither=Image.Dither.NONE) for img, _, _ in kept]
    durations = [max(1, int(t * 1000)) for _, t, _ in kept]

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    frames[0].save(
        args.out, save_all=True, append_images=frames[1:],
        duration=durations, loop=0, optimize=True,
    )
    total = sum(durations) / 1000
    kb = os.path.getsize(args.out) / 1024
    print(f"wrote {args.out}: {len(frames)} frames, {total:.1f}s, {kb:.0f} KB")

    # Keep a few extracted frames for eyeball checks.
    check_dir = os.path.join(tempfile.gettempdir(), "grc-gif-check")
    os.makedirs(check_dir, exist_ok=True)
    for f in Path(check_dir).glob("check-*.png"):
        f.unlink()
    for i in range(0, len(frames), max(1, len(frames) // 6)):
        frames[i].convert("RGB").save(os.path.join(check_dir, f"check-{i:03d}.png"))
    print(f"check frames in {check_dir}")


if __name__ == "__main__":
    main()