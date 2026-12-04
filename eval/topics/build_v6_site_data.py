"""Load a 25-pair pilot set into the v6 study sites and SQL.

Reads runs/<folder>/selection_normal.json and selection_bad.json (5 groups: 4 normal + 1 bad pair each,
from select_review_set.py --stage subset-25) and rewrites, for both hosting folders (eval-v6-netlify,
eval-v6-cloudflare) and the local preview (eval-v6-web):
  qa_data.json      the 25 pairs with their clip windows (eval/widen_timestamps.py spans) and video links
  versions.json     the five groups: 4 normal pairs in random order (seed 42), with the bad pair at a
                    different position in each group
  transcripts.json  the caption segments of each source video; a video already in the sites keeps its
                    current segments, a new one takes <Dataset>/<video>/Transcript/transcript-en.json
  config.js         ONLY_APPROACHES gains the set's two approaches
  preview-data.js   (eval-v6-web only) the three files above, inlined for the backend-free preview
and eval-v6-sql/02_load_version_pairs_v6.sql (fresh database) and 02b_replace_version_pairs_v6.sql (a
database that already holds an earlier selection but no assignments or ratings).

Usage: python eval/topics/build_v6_site_data.py --generator qwen3.5-plus --folder review_set_qwen3.5-plus-25
"""
import argparse
import hashlib
import json
import random
import re
from pathlib import Path

import select_review_set as S

REPO = S.REPO
SITES = ["eval-v6-netlify", "eval-v6-cloudflare"]
PREVIEW = "eval-v6-web"
SQL = REPO / "eval-v6-sql"


def spans_for(approach):
    f = REPO / "eval" / "widened_timestamps" / f"{approach}.json"
    return json.loads(f.read_text())["spans"] if f.exists() else {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--generator", choices=list(S.GENERATORS), required=True)
    ap.add_argument("--folder", required=True, help="the 25-pair set's folder under eval/topics/runs")
    args = ap.parse_args()
    S.use(args.generator)
    folder = S.HERE / "runs" / args.folder
    normal = json.loads((folder / "selection_normal.json").read_text())["groups"]
    bad = json.loads((folder / "selection_bad.json").read_text())["groups"]
    assert len(normal) == 5 and all(len(g) == 4 for g in normal) and all(len(g) == 1 for g in bad)

    pairs = S.load_pairs()
    pairs.update({json.loads(l)["pair_id"]: json.loads(l) for l in S.BAD_PAIRS.open()})
    widened = spans_for(S.G.get("widened", ""))
    titles = json.loads((S.HERE / "video_titles.json").read_text())
    rng = random.Random(S.SEED)

    bad_slot = rng.sample(range(5), 5)
    versions, qa, videos = {}, [], {}
    for gi, (gn, gb) in enumerate(zip(normal, bad), 1):
        order = [c["pair_id"] for c in gn]
        rng.shuffle(order)
        # The bad pair takes a different position in each group (a random permutation of 1-5), so reviewers
        # cannot expect it in one place.
        order.insert(bad_slot[gi - 1], gb[0]["pair_id"])
        versions[str(gi)] = order
        for p in order:
            d = pairs[p]
            approach = re.match(r"\w+?_v\d+_(.+)_q\d+$", p).group(1)
            span = widened.get(p) or spans_for(approach).get(p)
            if not span:
                raise SystemExit(f"{p}: no clip window")
            qa.append({"uid": p, "dataset": d["dataset"], "video": d["video"], "approach": approach,
                       "question": d["question"], "answer": d["answer"], "t": span["t"], "ts": "widened",
                       "te": span["te"], "t_model": span["t_model"], "te_model": span["te_model"],
                       "timestamp_method": span["method"]})
            yt = titles[f"{d['dataset']} {d['video']}"]["youtube_id"]
            videos.setdefault(d["dataset"], {})[str(d["video"])] = {
                "url": f"https://www.youtube.com/watch?v={yt}", "language": "English"}
    qa_data = {"pairs": qa, "videos": videos}
    version_file = {"provisional": False, "pairs_per_version": 5, "versions": versions}

    current = json.loads((REPO / SITES[0] / "transcripts.json").read_text())
    transcripts, source = {}, {}
    for p in qa:
        ds, v = p["dataset"], str(p["video"])
        if ds in transcripts and v in transcripts[ds]:
            continue
        if v in current.get(ds, {}):
            segs, source[(ds, v)] = current[ds][v], "kept from the earlier v6 sites"
        else:
            raw = json.loads((REPO / ds / v / "Transcript" / "transcript-en.json").read_text())
            segs = [{"start": round(float(s["start"]), 3), "end": round(float(s["end"]), 3), "text": s["text"].strip()}
                    for s in raw if str(s.get("text", "")).strip()]
            source[(ds, v)] = "the repository transcript (transcript-en.json)"
        transcripts.setdefault(ds, {})[v] = segs

    dump = lambda o: json.dumps(o, indent=1, ensure_ascii=False) + "\n"  # noqa: E731
    approaches = sorted({p["approach"] for p in qa})
    for site in SITES + [PREVIEW]:
        d = REPO / site
        cfg = (d / "config.js").read_text()
        block = re.search(r"ONLY_APPROACHES: \[\n(.*?)  \],", cfg, re.S)
        listed = re.findall(r'"([^"]+)"', block.group(1))
        listed += [a for a in approaches if a not in listed]
        cfg = cfg[:block.start(1)] + "".join(f'    "{a}",\n' for a in listed) + cfg[block.end(1):]
        (d / "config.js").write_text(cfg)
        if site == PREVIEW:
            head = "// v6 Q&As, group assignments, and transcripts for the local preview.\n"
            inline = {"qa_data.json": qa_data, "versions.json": version_file, "transcripts.json": transcripts}
            (d / "preview-data.js").write_text(
                head + "window.EVAL_PREVIEW_DATA = JSON.parse(" + json.dumps(json.dumps(inline, ensure_ascii=False)) + ");\n")
            continue
        (d / "qa_data.json").write_text(json.dumps(qa_data, ensure_ascii=False, separators=(",", ":")))  # minified, as shipped
        (d / "versions.json").write_text(dump(version_file))
        (d / "transcripts.json").write_text(json.dumps(transcripts, ensure_ascii=False))
    sha = hashlib.sha256((REPO / SITES[0] / "qa_data.json").read_bytes()).hexdigest()

    approach_of = {p["uid"]: p["approach"] for p in qa}
    rows = ",\n".join(f"    ({v}, {i}, '{p}', '{pairs[p]['dataset']}', {pairs[p]['video']}, '{approach_of[p]}')"
                      for v, ids in versions.items() for i, p in enumerate(ids, 1))
    insert = ("insert into public.version_pairs_v6\n    (eval_version, position, qa_uid, dataset, video, approach)\n"
              f"values\n{rows};\n")
    check = ("do $$\nbegin\n    if (select count(*) from public.version_pairs_v6) <> 25 then\n"
             "        raise exception 'expected 25 version pairs';\n    end if;\nend\n$$;\n\ncommit;\n")
    name = S.G["name"]
    load = (SQL / "02_load_version_pairs_v6.sql").read_text()
    start, end = load.index("insert into public.version_pairs_v6"), load.index("do $$", load.index("insert into public.version_pairs_v6"))
    load = re.sub(r"-- qa_data.json sha256: \w+", f"-- qa_data.json sha256: {sha}", load[:start]) + insert + "\n" + load[end:]
    load = re.sub(r"^-- Loads batch 1 .*$", f"-- Loads batch 1 (versions 1-5, 5 x 5 Q&As, {name} pilot) of the v6 study into "
                  "public.version_pairs_v6.", load, count=1, flags=re.M)
    (SQL / "02_load_version_pairs_v6.sql").write_text(load)
    (SQL / "02b_replace_version_pairs_v6.sql").write_text(
        f"-- Replaces the v6 selection with the {name} pilot in versions.json (both site folders), for a\n"
        "-- database where 02_load_version_pairs_v6.sql already loaded an earlier selection.\n"
        f"-- qa_data.json sha256: {sha}\n--\n"
        "-- It stops before any write if anyone has been assigned a version or has rated a Q&A: ratings must\n"
        "-- never be attached to pairs they were not given. Run 03_verify_v6.sql afterwards.\n\n"
        "begin;\nselect pg_advisory_xact_lock(hashtext('public.claim_version_v6'));\n\n"
        "do $$\nbegin\n    if exists (select 1 from public.assignments_v6) or exists (select 1 from public.ratings_v6) then\n"
        "        raise exception 'v6 already has assignments or ratings; nothing changed';\n    end if;\nend\n$$;\n\n"
        "delete from public.version_pairs_v6;\n\n" + insert + "\n" + check)
    print(f"{len(qa)} pairs, {sum(map(len, transcripts.values()))} videos -> {', '.join(SITES + [PREVIEW])} and "
          f"eval-v6-sql/02*.sql (qa_data sha256 {sha[:12]})")
    for (ds, v), s in sorted(source.items()):
        print(f"  {ds} {v}: transcript {s}")


if __name__ == "__main__":
    main()
