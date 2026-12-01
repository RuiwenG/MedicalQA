#!/usr/bin/env python3
"""Build the distillation training set from the two teachers' judged training pairs.

For every video in train_split.csv:
1. keep each teacher's pairs that the selection judge (gpt-oss) passed on all five
   criteria (Care Safety "No" counts as a pass, the other four "Yes");
2. merge them, Qwen3.8-Max first (its pairs are more often standalone), adding a
   Qwen4-Max pair only if its question's cosine similarity to every question already
   kept is below THRESHOLD (all-mpnet-base-v2, the encoder used for the timestamps).

Writes distill/train.jsonl and distill/validation.jsonl, one line per video:
    {"base": "Train", "video": 4, "split": "train", "pairs": [{"question", "answer",
     "timestamp", "time_start_sec", "time_end_sec", "teacher", "uid"}, ...]}
and distill/summary.json with the counts. Videos with no passing pair are left out.
The transcript is not copied; read it from Train/<video>/Transcript/transcript-en.json.

    HF_HUB_OFFLINE=1 python build_distill_set.py   # needs sentence-transformers
"""
import csv
import glob
import json
import statistics
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent
OUT = REPO / "distill"
JUDGE = "gpt-oss-120b-mxfp4-bf16"
TEACHERS = ["qwen3.8-max", "qwen4-max"]  # merge order
THRESHOLD = 0.90
ENCODER = "sentence-transformers/all-mpnet-base-v2"
CRITERIA = ["Trustworthiness", "Clarity", "Usefulness", "Care Safety", "Standalone"]


def passes(row):
    for m in CRITERIA:
        v = (row.get(f"Q&A {m} Yes/No") or "").strip().lower()
        if v != ("no" if m == "Care Safety" else "yes"):
            return False
    return True


def judged(teacher):
    files = sorted(f for f in glob.glob(str(REPO / f"eval/results/*_{JUDGE}_train-{teacher}-v3-*clip-run1_full_Eval_*.csv"))
                   if "-v6-" not in f)  # v3-form runs only; passes() reads the v3 columns
    if not files:
        raise SystemExit(f"no {JUDGE} results for {teacher}")
    with open(files[-1], newline="", encoding="utf-8") as f:
        return {r["QA ID"]: passes(r) for r in csv.DictReader(f) if (r.get("Q&A Clarity Yes/No") or "").strip()}


def main():
    from sentence_transformers import SentenceTransformer
    encoder = SentenceTransformer(ENCODER)
    with open(REPO / "train_split.csv", newline="", encoding="utf-8") as f:
        split = {int(r["index"]): r["split"] for r in csv.DictReader(f)}
    verdicts = {t: judged(t) for t in TEACHERS}

    stats = Counter()
    per_video = {"train": [], "validation": []}
    OUT.mkdir(exist_ok=True)
    outs = {s: open(OUT / f"{s}.jsonl", "w", encoding="utf-8") for s in per_video}
    for video in sorted(split):
        s = split[video]
        candidates = []
        for t in TEACHERS:
            final = REPO / "Train" / str(video) / f"SingleAgent-{t}-v3" / "QA results" / "finalQA.json"
            if not final.exists():
                continue
            for n, qa in enumerate(json.loads(final.read_text(encoding="utf-8")), 1):
                uid = f"Train_v{video}_SingleAgent-{t}-v3_q{n}"
                stats[f"{s}:{t}:generated"] += 1
                if uid not in verdicts[t]:
                    stats[f"{s}:{t}:unjudged"] += 1
                    continue
                if not verdicts[t][uid]:
                    continue
                stats[f"{s}:{t}:passed"] += 1
                candidates.append({"question": qa["question"].strip(), "answer": qa["answer"].strip(),
                                   "timestamp": qa.get("timestamp"), "time_start_sec": qa.get("time_start_sec"),
                                   "time_end_sec": qa.get("time_end_sec"), "teacher": t, "uid": uid})
        if not candidates:
            stats[f"{s}:videos_empty"] += 1
            continue
        emb = encoder.encode([c["question"] for c in candidates], normalize_embeddings=True)
        kept, kept_idx = [], []
        for i, c in enumerate(candidates):
            if kept_idx and max(float(emb[i] @ emb[j]) for j in kept_idx) >= THRESHOLD:
                stats[f"{s}:{c['teacher']}:duplicate"] += 1
                continue
            kept.append(c)
            kept_idx.append(i)
            stats[f"{s}:{c['teacher']}:kept"] += 1
        per_video[s].append(len(kept))
        outs[s].write(json.dumps({"base": "Train", "video": video, "split": s, "pairs": kept},
                                 ensure_ascii=False) + "\n")
    for fh in outs.values():
        fh.close()

    summary = {"judge": JUDGE, "teachers": TEACHERS, "threshold": THRESHOLD, "counts": dict(sorted(stats.items()))}
    for s, counts in per_video.items():
        summary[s] = {"videos": len(counts), "pairs": sum(counts),
                      "median_per_video": statistics.median(counts), "min": min(counts), "max": max(counts)}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
