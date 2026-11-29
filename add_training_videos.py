#!/usr/bin/env python3
"""Add YouTube videos or whole playlists to the fine-tuning set (train.csv).

The training set must never share a video with the evaluation set, so every video is
checked against the playlist CSVs (test_dataset.csv, teepa.csv, ftd.csv, gems.csv,
odj.csv, sup.csv), the videos deleted from them (eval/excluded_videos.json
youtube_ids), train.csv itself and train_excluded.csv. A video found in any of them
is reported and skipped.

The length rule used for the evaluation videos applies too: a video under 5.6 minutes
(the pipeline's 4-pair minimum asks more than its content supports) or over 75 minutes
goes to train_excluded.csv with its reason instead of train.csv, so it is never added
later. The rest are appended with the next free index. Other exclusions (language, not
caregiver education) are made by hand with --exclude.

    python add_training_videos.py "https://www.youtube.com/watch?v=...&list=PL..."
    python add_training_videos.py URL [URL ...] --dry-run

A watch URL with a list= parameter adds the whole playlist; without one, the single
video. Transcripts then go to Train/<index>/ like the other playlists:

    python download_transcripts.py --csv train.csv --base Train
"""
import argparse
import csv
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlparse

REPO = Path(__file__).resolve().parent
TRAIN = REPO / "train.csv"
EXCLUDED = REPO / "train_excluded.csv"
MIN_MINUTES, MAX_MINUTES = 5.6, 75.0
EVAL_CSVS = {"Master": "test_dataset.csv", "Teepa": "teepa.csv", "FTD": "ftd.csv",
             "GEMS": "gems.csv", "ODJ": "odj.csv", "SUP": "sup.csv"}
FIELDS = ["index", "url", "language", "title", "minutes", "channel",
          "playlist_id", "playlist_title", "playlist_position", "added"]
EXCLUDED_FIELDS = ["url", "title", "minutes", "playlist_title", "reason", "added"]
VIDEO_ID = re.compile(r"(?:v=|youtu\.be/|/shorts/|/embed/|/live/)([A-Za-z0-9_-]{11})")


def video_id(url):
    m = VIDEO_ID.search(url or "")
    return m.group(1) if m else None


def used_videos():
    """YouTube id -> where it is already used, e.g. 'eval FTD/2' or 'train 7'."""
    used = {}
    for base, name in EVAL_CSVS.items():
        with open(REPO / name, newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                if vid := video_id(row["url"]):
                    used[vid] = f"eval {base}/{row['index']}"
    excluded = json.loads((REPO / "eval/excluded_videos.json").read_text(encoding="utf-8"))
    for where, vid in excluded.get("youtube_ids", {}).items():
        used.setdefault(vid, f"eval {where} (deleted, excluded)")
    for row in read_train():
        used.setdefault(video_id(row["url"]), f"train {row['index']}")
    for row in read_csv(EXCLUDED):
        used.setdefault(video_id(row["url"]), f"excluded from training: {row['reason']}")
    return used


def read_csv(path):
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def read_train():
    return read_csv(TRAIN)


def append_csv(path, fields, rows):
    new_file = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        if new_file:
            writer.writeheader()
        writer.writerows(rows)


def length_reason(minutes):
    if minutes is None:
        return None
    if minutes < MIN_MINUTES:
        return f"under {MIN_MINUTES:g} minutes"
    if minutes > MAX_MINUTES:
        return f"over {MAX_MINUTES:g} minutes"
    return None


def list_videos(url):
    """Entries of a playlist, or the one video, via yt-dlp (no download)."""
    query = parse_qs(urlparse(url).query)
    target = (f"https://www.youtube.com/playlist?list={query['list'][0]}"
              if "list" in query else url)
    out = subprocess.run(
        [sys.executable, "-m", "yt_dlp", "--flat-playlist", "--dump-single-json", target],
        capture_output=True, text=True, check=True).stdout
    info = json.loads(out)
    if info.get("_type") != "playlist":
        return [{"id": info["id"], "title": info.get("title", ""), "duration": info.get("duration"),
                 "channel": info.get("channel") or info.get("uploader", ""),
                 "playlist_id": "", "playlist_title": "", "playlist_position": ""}]
    return [{"id": e["id"], "title": e.get("title", ""), "duration": e.get("duration"),
             "channel": e.get("channel") or info.get("channel") or info.get("uploader", ""),
             "playlist_id": info["id"], "playlist_title": info.get("title", ""),
             "playlist_position": i}
            for i, e in enumerate(info.get("entries") or [], 1)]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("urls", nargs="+")
    ap.add_argument("--language", default="English")
    ap.add_argument("--dry-run", action="store_true", help="report only, do not write train.csv")
    ap.add_argument("--exclude", metavar="REASON",
                    help="record every new video in train_excluded.csv with this reason instead "
                         "of adding it (e.g. 'not caregiver education')")
    args = ap.parse_args(argv)

    used = used_videos()
    rows = read_train()
    next_index = max((int(r["index"]) for r in rows), default=0) + 1
    added, dropped = [], []
    for url in args.urls:
        for v in list_videos(url):
            minutes = f"{v['duration'] / 60:.1f}" if v["duration"] else ""
            label = f"{v['id']}  {minutes:>6} min  {v['title']}"
            if v["id"] in used:
                print(f"skip  {label}  [already used: {used[v['id']]}]")
                continue
            if not v["title"] or not v["duration"]:
                # private, deleted or taken down: the playlist still lists it, without metadata
                print(f"skip  {label}  [unavailable: no title or length]")
                continue
            reason = length_reason(float(minutes) if minutes else None) or args.exclude
            if reason:
                print(f"drop  {label}  [{reason}]")
                used[v["id"]] = f"excluded from training: {reason}"
                dropped.append({"url": f"https://www.youtube.com/watch?v={v['id']}", "title": v["title"],
                                "minutes": minutes, "playlist_title": v["playlist_title"],
                                "reason": reason, "added": date.today().isoformat()})
                continue
            row = {"index": next_index, "url": f"https://www.youtube.com/watch?v={v['id']}",
                   "language": args.language, "title": v["title"], "minutes": minutes,
                   "channel": v["channel"], "playlist_id": v["playlist_id"],
                   "playlist_title": v["playlist_title"],
                   "playlist_position": v["playlist_position"], "added": date.today().isoformat()}
            print(f"add   {label}  -> train {next_index}")
            used[v["id"]] = f"train {next_index}"
            added.append(row)
            next_index += 1

    if not args.dry_run:
        if added:
            append_csv(TRAIN, FIELDS, added)
        if dropped:
            append_csv(EXCLUDED, EXCLUDED_FIELDS, dropped)
    total = len(rows) + (0 if args.dry_run else len(added))
    print(f"{len(added)} new video(s), {len(dropped)} excluded"
          f"{' (dry run, nothing written)' if args.dry_run else ''}; train.csv holds {total}.")


if __name__ == "__main__":
    main()
