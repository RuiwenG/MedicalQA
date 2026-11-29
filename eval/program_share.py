#!/usr/bin/env python3
"""Share of a video's questions that are about a training program rather than caregiving.

This is the rule behind eval/excluded_videos.json: a video is flagged when more than
14% of its generated questions name a program, certification, trainer, consultant,
workbook, webinar series or course (keyword match on the question text). It was
measured on the Qwen3-14B v3 questions on 2026-10-25; Teepa/5 (1 of 4) and SUP/14
(6 of 42) were over the line but kept by hand.

    python eval/program_share.py --approach SingleAgent-qwen3-14b-v3
    python eval/program_share.py --approach SingleAgent-qwen3.5-plus-v3 --bases Train

Prints one line per flagged video and, with --all, every video.
"""
import argparse
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PROGRAM = re.compile(r"\b(PAC|GEMS?|CPSS|certifi\w*|certified|trainer|consultant|Teepa|"
                     r"Positive Approach|workbook|webinar|series|course)\b", re.I)
THRESHOLD = 0.14
BASES = ("Master", "Teepa", "ODJ", "SUP", "GEMS", "FTD")


def questions(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    pairs = data if isinstance(data, list) else data.get("qa_pairs", data.get("pairs", []))
    return [p.get("question") or p.get("Question") or "" for p in pairs]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--approach", required=True, help="output folder inside each video")
    ap.add_argument("--bases", nargs="+", default=list(BASES))
    ap.add_argument("--root", type=Path, default=REPO)
    ap.add_argument("--all", action="store_true", help="print every video, not only flagged ones")
    args = ap.parse_args(argv)

    flagged = []
    for base in args.bases:
        folder = args.root / base
        if not folder.is_dir():
            continue
        for video in sorted((p for p in folder.iterdir() if p.name.isdigit()), key=lambda p: int(p.name)):
            path = video / args.approach / "QA results" / "finalQA.json"
            if not path.exists():
                continue
            qs = questions(path)
            hits = sum(bool(PROGRAM.search(q)) for q in qs)
            share = hits / len(qs) if qs else 0.0
            over = share > THRESHOLD
            if over:
                flagged.append(f"{base}/{video.name}")
            if over or args.all:
                print(f"{'FLAG' if over else '    '} {base}/{video.name}: {hits} of {len(qs)} ({share:.1%})")
    print(f"{len(flagged)} video(s) over {THRESHOLD:.0%}: {' '.join(flagged)}")


if __name__ == "__main__":
    main()
