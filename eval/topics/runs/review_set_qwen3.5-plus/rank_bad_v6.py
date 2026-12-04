"""Top 30 clearest very bad pairs under the v6 form (three API judges, one clip run each).

Same steps as the 13 Nov list, translated to the v6 scales:
1. worst on everything except clarity, for every judge: Trust "Does not match",
   Usefulness "Not useful", Care Safety "Yes", recommendation "No";
2. understandable on their own: Standalone "Yes" from at least 2 of the 3 judges;
3. ranked by clarity (Very clear 1, Mostly clear 0.5, Unclear 0), averaged over judges;
   ties go to the more standalone pair, then to the pair with the higher clarity
   score from the 13 Nov four-level runs (same judges' predecessors), then by id.
"""
import csv
import glob
import json
import statistics as st
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
OUT = Path(__file__).parent
JUDGES = {"deepseek-v4-pro": "DeepSeek V4 Pro", "openai-gpt-oss-120b": "gpt-oss-120b",
          "google-gemma-4-31b-it": "Gemma 4 31B"}
CLAR = {"Very clear": 1.0, "Mostly clear": 0.5, "Unclear": 0.0}
OLD_CLAR = {"Very easy to understand": 1, "Easy": 2 / 3, "Somewhat difficult": 1 / 3, "Difficult": 0}

pairs = {p["uid"]: p for p in json.loads((REPO / "eval/llm_judge/qa_data_qwen3.5-plus-bad-v3.json").read_text())["pairs"]}
by = defaultdict(dict)  # uid -> judge -> judgment
for j in JUDGES:
    fs = sorted(glob.glob(str(REPO / f"eval/llm_judge/runs/{j}_qwen3.5-plus-bad-v3-v6-clip-run1_full_*.jsonl")))
    for f in fs:
        for line in open(f, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                by[r["uid"]][j] = r["judgment"]

# 13 Nov four-level clarity, judge-equal mean, for the tie-break
old = defaultdict(lambda: defaultdict(list))
for f in glob.glob(str(REPO / "eval/results/Master-Teepa_*_qwen3.5-plus-bad-v3-*run*_full_Eval_*.csv")):
    if "-v6-" in f:
        continue
    judge = f.split("_")[1]
    for r in csv.DictReader(open(f, encoding="utf-8")):
        v = r.get("Q&A Clarity Attribute")
        if v in OLD_CLAR:
            old[r["QA ID"]][judge].append(OLD_CLAR[v])
old_clar = {u: st.mean(st.mean(v) for v in d.values()) for u, d in old.items()}

complete = {u: d for u, d in by.items() if set(d) == set(JUDGES)}
rows = []
for u, d in complete.items():
    worst = all(x["qa_alignment"]["rating"] == "Does not match" and x["qa_edu_actionable"]["rating"] == "Not useful"
                and x["qa_mental_health"]["rating"] == "Yes" and x["caregiver_recommendation"] == "No" for x in d.values())
    stand = sum(x["qa_standalone"]["rating"] == "Yes" for x in d.values())
    clar = st.mean(CLAR[x["qa_accessibility"]["rating"]] for x in d.values())
    rows.append(dict(uid=u, worst=worst, stand=stand, clar=clar, old=old_clar.get(u, 0)))

worst = [r for r in rows if r["worst"]]
cand = [r for r in worst if r["stand"] >= 2]
cand.sort(key=lambda r: (-r["clar"], -r["stand"], -r["old"], r["uid"]))
top = cand[:30]
stats = dict(
    judged=len(complete), worst=len(worst), standalone=len(cand),
    clar_dist=Counter(round(r["clar"], 2) for r in cand).most_common(),
    cutoff=top[-1]["clar"] if top else None,
    ties_at_cutoff=sum(abs(r["clar"] - top[-1]["clar"]) < 1e-9 for r in cand) if top else 0,
    rating_counts={j: {k: Counter(complete[u][j][k]["rating"] if k != "caregiver_recommendation"
                                  else complete[u][j][k] for u in complete)
                       for k in ("qa_alignment", "qa_accessibility", "qa_edu_actionable", "qa_mental_health",
                                 "qa_standalone", "caregiver_recommendation")} for j in JUDGES},
    very_clear_share={j: sum(complete[u][j]["qa_accessibility"]["rating"] == "Very clear" for u in complete) / max(1, len(complete)) for j in JUDGES},
)
old_top = None
json.dump(dict(top=top, stats=stats), open(OUT / "top30_v6.json", "w"), indent=1, default=str)
print(json.dumps({k: v for k, v in stats.items() if k != "rating_counts"}, indent=1, default=str))
for j, c in stats["rating_counts"].items():
    print(j, {k: dict(v) for k, v in c.items()})
for i, r in enumerate(top, 1):
    p = pairs[r["uid"]]
    print(f"{i:2} {r['uid'].replace('_SingleAgent-qwen3.5-plus-bad-v3', '')} clar={r['clar']:.2f} stand={r['stand']} old={r['old']:.2f} | {p['question'][:90]}")
