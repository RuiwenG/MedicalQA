"""Write a review set as a spreadsheet: one row per pair, group by group (highly rated, low rated, then bad).

Columns: Group, Type, Bad rank, Topic, Video, Clip (the widened span, else the generator's timestamp),
Question, Answer, and every judge's ratings (criteria passed and "recommend as is", out of its runs).

Usage: python eval/topics/export_review_csv.py --generator qwen3.5-plus [--folder review_set_qwen3.5-plus-25]
       -> <folder>/review_set.csv (default folder: the generator's 100-pair set)
"""
import argparse
import csv
import json
import re

import select_review_set as S

TYPE = {"high": "Highly rated", "low": "Low rated", "bad": "Bad"}


def clock(sec):
    return f"{int(sec) // 60}:{int(sec) % 60:02d}"


def clip(pair_id, widened):
    ds, v, approach, q = re.match(r"(\w+?)_v(\d+)_(.+)_q(\d+)$", pair_id).groups()
    w = widened.get(pair_id)
    if w:
        return f"{clock(w['t'])}-{clock(w['te'])}"
    row = json.loads((S.REPO / ds / v / approach / "QA results" / "finalQA.json").read_text())[int(q) - 1]
    return row.get("timestamp") or ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--generator", choices=list(S.GENERATORS), required=True)
    ap.add_argument("--folder", help="review-set folder under runs/ (default: the generator's 100-pair set)")
    args = ap.parse_args()
    S.use(args.generator)
    folder = S.HERE / "runs" / (args.folder or S.G["out"])
    normal = json.loads((folder / "selection_normal.json").read_text())["groups"]
    bad = json.loads((folder / "selection_bad.json").read_text())["groups"]
    pairs = S.load_pairs()
    pairs.update({json.loads(l)["pair_id"]: json.loads(l) for l in S.BAD_PAIRS.open()})
    names = {t["id"]: t["name"] for t in json.loads((S.HERE / "codebook_v1.json").read_text())["topics"]}
    spans = S.REPO / "eval" / "widened_timestamps" / f"{S.G.get('widened', '')}.json"
    widened = json.loads(spans.read_text())["spans"] if S.G.get("widened") and spans.exists() else {}
    ids = {c["pair_id"] for g in normal + bad for c in g}
    ratings = S.read_ratings(S.normal_files(), ids)
    if S.G.get("bad_judged"):
        for p, r in S.read_ratings(S.judge_files(S.G["bad_judged"]), ids).items():
            ratings[p] = r
    judges = [k for k in S.JUDGES if any(ratings[p].get(k) for p in ids)]
    rows = []
    for gi, (gn, gb) in enumerate(zip(normal, bad), 1):
        for c in sorted(gn, key=lambda c: c["class"] != "high") + gb:  # highly rated, low rated, then bad
            p, d = c["pair_id"], pairs[c["pair_id"]]
            row = {"Group": gi, "Type": TYPE[c["class"]], "Bad rank": c.get("rank", ""),
                   "Topic": f"{c.get('topic', '')} {names.get(c.get('topic', ''), '')}".strip(),
                   "Video": f"{d['dataset']} {d['video']}", "Clip": clip(p, widened),
                   "Question": d["question"], "Answer": d["answer"]}
            for k in judges:
                runs = ratings[p].get(k, [])
                name = S.JUDGES[k][0]
                row[f"{name}: all criteria passed"] = f"{sum(all(r['criteria'].values()) for r in runs)}/{len(runs)}" if runs else ""
                row[f"{name}: recommend as is"] = f"{sum(r['recommendation'] == 'Yes' for r in runs)}/{len(runs)}" if runs else ""
            row["Pair ID"] = p
            rows.append(row)
    out = folder / "review_set.csv"
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} pairs -> {out.relative_to(S.REPO)}")


if __name__ == "__main__":
    main()
