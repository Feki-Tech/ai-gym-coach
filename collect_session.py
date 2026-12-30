"""collect_session.py — a folder of phone clips in, labeled training windows out.

Real movement is what the exercise classifier is missing (docs/
DATA_COLLECTION.md). Film each exercise as its own clip, name the file after
it, and let this script do the rest:

    clips/squat.mp4  clips/squat_2.mov  clips/push-up.mp4  clips/plank_side.mp4 ...

    python collect_session.py clips/             # training windows
    python collect_session.py clips/ --train     # ...and retrain through the gate
    python collect_session.py day3/ --holdout    # a session that only ever JUDGES
    python collect_session.py clips/ --dry-run   # show labels, run nothing

Clips are remembered by content (<out>.clips.json), so running it again on a
folder that gained two files only processes those two. A clip used for training
is refused as holdout and the other way round. Only the 38 derived numbers per
window are stored: no video, no landmarks.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

import pose_coach

HERE = os.path.dirname(os.path.abspath(__file__))
VIDEO_EXT = (".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm")
DEFAULT_OUT = "me.windows.jsonl"
DEFAULT_HOLDOUT = "holdout.windows.jsonl"
MIN_WINDOWS = 5


def label_for(filename: str) -> str | None:
    """Exercise a clip shows, from its name: 'Push-Up 2.MOV' -> 'pushup'.
    None when no trainable class matches (bench is manual-only)."""
    stem = re.sub(r"[^a-z]+", "", os.path.splitext(
        os.path.basename(filename))[0].lower())
    hits = [c for c in pose_coach.ML_CLASSES if stem.startswith(c.replace("_", ""))]
    return max(hits, key=len) if hits else None


def find_clips(folder: str) -> tuple[list[tuple[str, str]], list[str]]:
    """([(path, label)], [videos whose name matches no exercise])."""
    known, unknown = [], []
    for name in sorted(os.listdir(folder)):
        if not name.lower().endswith(VIDEO_EXT) or name.startswith("."):
            continue
        path = os.path.join(folder, name)
        label = label_for(name)
        if label:
            known.append((path, label))
        else:
            unknown.append(name)
    return known, unknown


def clip_id(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()[:16]


def _ledger(out: str) -> dict:
    try:
        with open(out + ".clips.json", encoding="utf-8") as fh:
            d = json.load(fh)
            return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_ledger(out: str, d: dict) -> None:
    tmp = out + ".clips.json.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(d, fh, indent=1)
    os.replace(tmp, out + ".clips.json")


def run_clip(path: str, label: str, out: str) -> int:
    """One clip through the real pipeline. Its own process: MediaPipe state
    never carries over from one clip to the next."""
    with tempfile.TemporaryDirectory() as td:      # not a workout: no log entry
        return subprocess.run(
            [sys.executable, os.path.join(HERE, "pose_coach.py"),
             "--exercise", label, "--video", os.path.abspath(path),
             "--headless", "--no-voice", "--collect", os.path.abspath(out),
             "--log-file", os.path.join(td, "log.json")],
            stdout=subprocess.DEVNULL).returncode


def collect(folder: str, out: str, other: str, runner=run_clip,
            dry_run: bool = False) -> dict:
    """Process every new clip into `out`. `other` is the file for the opposite
    role: a clip already in there is refused. Returns counts."""
    clips, unknown = find_clips(folder)
    done, elsewhere = _ledger(out), _ledger(other)
    res = {"clips": 0, "windows": 0, "skipped": 0, "refused": 0, "failed": 0}
    for name in unknown:
        print(f"  ?  {name}: no exercise in the name — start it with one of "
              f"{', '.join(pose_coach.ML_CLASSES)}")
    for path, label in clips:
        name, cid = os.path.basename(path), clip_id(path)
        if cid in elsewhere:
            res["refused"] += 1
            print(f"  !  {name}: already used in {other} — a clip either "
                  "trains or judges, never both")
            continue
        if cid in done:
            res["skipped"] += 1
            print(f"  =  {name}: already collected ({done[cid]['windows']} windows)")
            continue
        if dry_run:
            print(f"  >  {name} -> {label}")
            continue
        before = len(pose_coach._read_collected(out))
        print(f"  >  {name} -> {label} ...", end=" ", flush=True)
        code = runner(path, label, out)
        n = len(pose_coach._read_collected(out)) - before
        if code != 0 and n == 0:
            res["failed"] += 1
            print(f"FAILED (exit {code}) — will be retried next time")
            continue
        print(f"{n} windows" + ("" if n >= MIN_WINDOWS else
              "  (few: whole body in frame? clip longer than 10 s?)"))
        done[cid] = {"file": name, "label": label, "windows": n}
        _save_ledger(out, done)
        res["clips"] += 1
        res["windows"] += n
    return res


def selftest() -> None:
    import io
    from contextlib import redirect_stdout
    print("== collect_session selftests ==")
    print("1) labels from file names:", end=" ")
    for name, want in {"squat.mp4": "squat", "Push-Up 2.MOV": "pushup",
                       "shoulder press.mp4": "shoulder_press",
                       "shoulder_press-3.mp4": "shoulder_press",
                       "Pull Up.mov": "pullup", "curls_left.mp4": "curl",
                       "bench.mp4": None, "IMG_1234.MOV": None}.items():
        assert label_for(name) == want, (name, label_for(name))
    print("OK")

    print("2) incremental, no pose session logged, role conflicts refused:", end=" ")
    calls = []

    def fake(path, label, out):
        calls.append(os.path.basename(path))
        if "broken" in path:
            return 1
        with open(out, "a", encoding="utf-8") as fh:
            for i in range(12):
                fh.write(json.dumps({"label": label, "x": [
                    float(len(calls) * 100 + i)] * pose_coach.NDIM}) + "\n")
        return 0

    with tempfile.TemporaryDirectory() as td, redirect_stdout(io.StringIO()) as log:
        clips = os.path.join(td, "clips")
        os.mkdir(clips)
        tr, ho = os.path.join(td, "t.jsonl"), os.path.join(td, "h.jsonl")

        def clip(name):
            with open(os.path.join(clips, name), "w") as fh:
                fh.write(name)
        for n in ("squat.mp4", "curl.mp4", "broken_x.mp4", "squat_broken.mp4", "notes.txt"):
            clip(n)
        assert collect(clips, tr, ho, fake, dry_run=True)["clips"] == 0 and not calls
        r = collect(clips, tr, ho, fake)
        assert r == {"clips": 2, "windows": 24, "skipped": 0, "refused": 0,
                     "failed": 1}, r
        assert "broken_x.mp4: no exercise" in log.getvalue()
        clip("plank.mp4")
        r = collect(clips, tr, ho, fake)
        assert (r["clips"], r["skipped"], r["failed"]) == (1, 2, 1), r
        n = len(calls)
        r = collect(clips, ho, tr, fake)               # same folder as holdout
        assert r["refused"] == 3 and r["clips"] == 0, r
        assert len(calls) == n + 1                     # only the failing clip ran
    print("OK")
    print("\nAll collect_session selftests passed.")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("folder", nargs="?", help="folder with one clip per exercise")
    ap.add_argument("--out", help=f"windows file (default {DEFAULT_OUT}, "
                                  f"{DEFAULT_HOLDOUT} with --holdout)")
    ap.add_argument("--holdout", action="store_true",
                    help="this session never trains: sample it into the "
                         f"committed eval set {pose_coach.EVAL_FILE}")
    ap.add_argument("--eval-per-class", type=int, default=20, metavar="N")
    ap.add_argument("--train", action="store_true",
                    help="retrain through the promotion gate afterwards")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest()
        return 0
    if not a.folder or not os.path.isdir(a.folder):
        ap.error("give the folder that holds your clips")
    if a.train and a.holdout:
        ap.error("--holdout sessions never train")
    out = a.out or (DEFAULT_HOLDOUT if a.holdout else DEFAULT_OUT)
    if not out.endswith(".windows.jsonl"):
        ap.error("--out must end in .windows.jsonl (that pattern is git-ignored)")
    other = DEFAULT_OUT if a.holdout else DEFAULT_HOLDOUT
    if not a.dry_run:
        pose_coach.ensure_model()              # once, not once per clip
    r = collect(a.folder, out, other, dry_run=a.dry_run)
    if a.dry_run:
        return 0
    print(f"\n{r['windows']} new windows from {r['clips']} clip(s); "
          f"{r['skipped']} already known, {r['refused']} refused, "
          f"{r['failed']} failed.\n")
    if a.holdout:
        pose_coach.export_eval_windows(out, per_class=a.eval_per_class, holdout=True)
    pose_coach.collect_report(DEFAULT_OUT if a.holdout else out)
    if a.train:
        return pose_coach.promote_classifier(collected=out)
    return 1 if r["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
