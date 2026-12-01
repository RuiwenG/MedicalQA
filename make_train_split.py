#!/usr/bin/env python3
"""Split train.csv into training and validation videos, keeping related videos together.

Pairs from one video, or from parts of one talk, must not land on both sides, or
validation loss measures memory rather than skill. Videos are grouped first, then whole
groups are drawn at random (fixed seed) until validation holds about 10% of the hours:

- parts of one series ("... Part 2", "Pt 3"), matched on the title with the part number
  removed; near-identical titles (typos, "Conversation"/"Conversations") are merged;
- every video of the "Making Visits Count" course playlist;
- pairs flagged by hand in MANUAL (shared footage found by transcript overlap, or a
  series whose titles carry no part number).

Writes train_split.csv: index, split (train/validation), group, minutes, title.

    python make_train_split.py            # writes train_split.csv
    python make_train_split.py --dry-run  # report only
"""
import argparse
import csv
import random
import re
from difflib import SequenceMatcher
from pathlib import Path

REPO = Path(__file__).resolve().parent
SEED, VALID_SHARE = 42, 0.10
WHOLE_PLAYLISTS = ["Alz Support Network: Making Visits Count"]
MANUAL = [
    ["69", "733"],           # 28% transcript overlap (dedup, 2026-11-29)
    ["784", "785", "786"],   # Mary Anne's respite program, one story in three videos
    ["653", "654"],          # Dementia Care Partner Talk Show 32/33, one interview
]
PART = re.compile(r"^(.*?)[\s,:.\-–|(]*\b(?:part|pt\.?)\s*(?:\d+|one|two|three|four|five|i{1,3}|iv|v)\b", re.I)


def series_key(title):
    m = PART.search(title)
    if not m:
        return None
    key = re.sub(r"\d+", " ", m.group(1).lower())
    key = re.sub(r"\bconversations?\b", "conversation", key)
    return re.sub(r"\W+", " ", key).strip()


class Groups:
    def __init__(self, ids):
        self.parent = {i: i for i in ids}

    def find(self, i):
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def join(self, ids):
        for i in ids[1:]:
            self.parent[self.find(i)] = self.find(ids[0])


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    with open(REPO / "train.csv", newline="", encoding="utf-8") as f:
        rows = {r["index"]: r for r in csv.DictReader(f)}
    groups = Groups(list(rows))

    keyed = {}
    for i, r in rows.items():
        if (k := series_key(r["title"])):
            keyed.setdefault((r["playlist_title"], k), []).append(i)
    keys = list(keyed)
    for a in range(len(keys)):
        for b in range(a + 1, len(keys)):
            (pa, ka), (pb, kb) = keys[a], keys[b]
            if pa == pb and SequenceMatcher(None, ka, kb).ratio() >= 0.85:
                groups.join(keyed[keys[a]] + keyed[keys[b]])
    for ids in keyed.values():
        groups.join(ids)
    for playlist in WHOLE_PLAYLISTS:
        groups.join([i for i, r in rows.items() if r["playlist_title"] == playlist])
    for ids in MANUAL:
        groups.join([i for i in ids if i in rows])

    members = {}
    for i in rows:
        members.setdefault(groups.find(i), []).append(i)
    order = sorted(members, key=lambda g: int(g))
    random.Random(SEED).shuffle(order)
    total = sum(float(r["minutes"]) for r in rows.values())
    valid, minutes = set(), 0.0
    for g in order:
        if minutes >= VALID_SHARE * total:
            break
        valid.add(g)
        minutes += sum(float(rows[i]["minutes"]) for i in members[g])

    out = []
    for i, r in sorted(rows.items(), key=lambda kv: int(kv[0])):
        g = groups.find(i)
        out.append({"index": i, "split": "validation" if g in valid else "train",
                    "group": min(members[g], key=int), "minutes": r["minutes"], "title": r["title"]})
    multi = [m for m in members.values() if len(m) > 1]
    n_valid = sum(o["split"] == "validation" for o in out)
    print(f"{len(rows)} videos in {len(members)} groups ({len(multi)} with several videos, "
          f"largest {max(map(len, multi))}); validation: {n_valid} videos, {minutes / 60:.1f} of "
          f"{total / 60:.1f} h ({minutes / total:.1%})")
    if not args.dry_run:
        with open(REPO / "train_split.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(out[0]))
            w.writeheader()
            w.writerows(out)
        print("wrote train_split.csv")


if __name__ == "__main__":
    main()
