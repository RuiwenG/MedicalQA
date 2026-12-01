#!/usr/bin/env python3
"""LLM-as-a-judge over the generated QA pairs, using the website's exact form.

Rates QA pairs with the same five metrics, attribute labels, Yes/No decisions,
error taxonomy, and caregiver recommendation as ``eval/web/index.html``, so the
judge's output lands in ``eval/results/`` as just another annotator and the
notebook's aggregation cell picks it up unchanged.

Two run modes:

``--mode pilot40``
    The exact 40-pair session a human gets from the pinned link
    ``?batch=1`` on the live pilot site (seed 42, 8 batches, anchor 20,
    MAX_PAIRS 40, DualAgent/RAG excluded). The assignment RNG below is a
    bit-exact port of the site's mulberry32/Fisher-Yates, verified against
    the site's own JavaScript.
``--mode full``
    Every pair in qa_data.json — including DualAgent and RAG, which humans
    are not rating in the pilot. This is the only evaluation those two
    approaches get.

The judge sees the video transcript (for the Alignment metric) but never the
approach name — the same blinding humans get. Calls are grouped by video with
the transcript in a stable prompt prefix, so DeepSeek's context cache makes
every call after a video's first nearly free on input.

Cost is computed from each response's usage block (cache-hit / cache-miss /
output) and printed as a running total.

    python eval/llm_judge/judge.py --mode pilot40
    python eval/llm_judge/judge.py --mode full --workers 6
"""
import argparse
import os
import csv
import json
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import requests

REPO = Path(__file__).resolve().parents[2]

# --- Where each judge model is served -------------------------------------
BACKENDS = {
    "deepseek": {
        "url": "https://api.deepseek.com/chat/completions",
        "key_env": "DEEPSEEK_API_KEY",
        "extra": {},
        # Bills a cached prompt prefix at ~1% of the miss rate, so pairs are
        # scheduled by video to keep each transcript prefix on one worker.
        "caches_prompts": True,
    },
    "openrouter": {
        "url": "https://openrouter.ai/api/v1/chat/completions",
        "key_env": "OPEN_ROUTER_API_KEY",
        # OpenRouter spreads an open-weight model across providers serving it at
        # different precisions (gpt-oss-120b: fp4, fp8 and bf16 all in the pool)
        # and routes on price/latency by default. A judge making fine ordinal
        # calls must not silently change precision between runs, so pin bf16 and
        # refuse fallbacks — an unavailable provider should fail loudly rather
        # than quietly downgrade the instrument.
        "extra": {"provider": {"quantizations": ["bf16"], "allow_fallbacks": False}},
    },
    # A vLLM server on a GPU node (slurm/run_judge_vllm.sh starts it). No key, and
    # vLLM's prefix cache rewards keeping a video's pairs together, like DeepSeek's.
    "vllm": {
        "url": os.getenv("VLLM_URL", "http://127.0.0.1:8000/v1/chat/completions"),
        "key_env": None,
        "extra": {},
        "caches_prompts": True,
    },
    # The lab Mac Studio (oMLX server, LAN only; needs the lab network). No key. It
    # batches concurrent requests (8 workers: ~104 tok/s total vs ~55 for one), so
    # run with --workers 8 and --reasoning-effort low. 16k context, so clip context
    # only: 13 of 74 Qwen3.5-9B full-transcript prompts exceed ~12k tokens.
    "macstudio": {
        "url": os.getenv("MACSTUDIO_URL", "http://10.10.50.253:8000/v1/chat/completions"),
        "key_env": None,
        "extra": {},
        "caches_prompts": True,
        # oMLX turns GLM's thinking off entirely under response_format=json_object
        # (0 reasoning tokens), so ask for plain text; the fenced JSON it returns is
        # parsed and validated like every other reply.
        "json_mode": False,
        # Its thinking runs to ~4k tokens on some pairs; 6000 cut a few off before the
        # answer. The clip prompts are ~2k tokens, so 12k still fits the 16k context.
        "max_tokens": 12000,
    },
}

# --- Judge models (USD per 1M tokens) --------------------------------------
# DeepSeek prices from api-docs.deepseek.com, 2026-08-07; it bills cached prompt
# prefixes at a steep discount, which is why "hit" and "miss" differ. OpenRouter
# exposes no prompt cache, so both rates are the same there.
MODELS = {
    "deepseek-v4-pro":     {"backend": "deepseek",
                            "prices": {"hit": 0.003625, "miss": 0.435, "out": 0.87}},
    "deepseek-v4-flash":   {"backend": "deepseek",
                            "prices": {"hit": 0.0028,   "miss": 0.14,  "out": 0.28}},
    "openai/gpt-oss-120b": {"backend": "openrouter",
                            "prices": {"hit": 0.037,    "miss": 0.037, "out": 0.17}},
    "google/gemma-3-27b-it": {"backend": "openrouter",
                              "prices": {"hit": 0.08, "miss": 0.08, "out": 0.16},
                              # The only bf16 host for this model (Novita) does not
                              # honour response_format, so the backend's bf16 pin would
                              # silently drop JSON mode. Pin the one fp8 host that
                              # supports it instead: a single named provider keeps the
                              # precision fixed from run to run, which is what the bf16
                              # pin exists to guarantee.
                              "extra": {"provider": {"order": ["DeepInfra"],
                                                     "quantizations": ["fp8"],
                                                     "require_parameters": True,
                                                     "allow_fallbacks": False}}},
    "google/gemma-4-31b-it": {"backend": "openrouter",
                              # DeepInfra fp8 bills $0.20/M input (checked against the
                              # OpenRouter activity page, 2026-10-20).
                              "prices": {"hit": 0.20, "miss": 0.20, "out": 0.40},
                              # Reasoning is supported but OFF by default for Gemma 4;
                              # without this flag it answers with no deliberation, the
                              # way Gemma 3 did.
                              # Pinned to one fp8 host rather than bf16: only two bf16
                              # hosts support JSON mode, and when one degraded the other
                              # rate-limited a full run down to ~4.5 pairs/min (2026-10-02).
                              # A single named provider keeps precision fixed run to run.
                              "extra": {"provider": {"order": ["DeepInfra"],
                                                     "quantizations": ["fp8"],
                                                     "require_parameters": True,
                                                     "allow_fallbacks": False},
                                        "reasoning": {"enabled": True}}},
    # Lab copy of Qwen/Qwen2.5-VL-72B-Instruct-AWQ on WAVE, served by vLLM (4-bit, free).
    "qwen2.5-vl-72b-awq": {"backend": "vllm",
                           "prices": {"hit": 0.0, "miss": 0.0, "out": 0.0}},
    # GLM 5.3 Flash on the lab Mac Studio (free). Thinks by default.
    "glm-5.3-flash": {"backend": "macstudio",
                      "prices": {"hit": 0.0, "miss": 0.0, "out": 0.0}},
    # Local MLX copies of the two OpenRouter judges, on the same Mac Studio. Not
    # bit-identical to the OpenRouter runs (gpt-oss: mxfp4 weights instead of bf16;
    # Gemma 4: 8-bit instead of DeepInfra fp8).
    "gpt-oss-120b-mxfp4-bf16": {"backend": "macstudio",
                                "prices": {"hit": 0.0, "miss": 0.0, "out": 0.0}},
    "gemma-4-31b-it-8bit": {"backend": "macstudio",
                            "prices": {"hit": 0.0, "miss": 0.0, "out": 0.0},
                            # Thinking is off unless the chat template is told to turn it
                            # on (reasoning_effort is ignored), matching the OpenRouter
                            # run's reasoning.enabled.
                            "extra": {"chat_template_kwargs": {"enable_thinking": True}}},
}

# Kept as a name so judge_no_transcript.py and older callers keep working.
PRICES = {name: cfg["prices"] for name, cfg in MODELS.items()}


def backend_for(model):
    """Endpoint, key name and provider-routing extras for a judge model.

    A model may override its backend's routing extras, for when the backend
    default (bf16 on OpenRouter) is wrong for that particular model.
    """
    try:
        cfg = MODELS[model]
        backend = dict(BACKENDS[cfg["backend"]])
    except KeyError:
        raise SystemExit(f"Unknown judge model {model!r}. Known: {', '.join(sorted(MODELS))}")
    if "extra" in cfg:
        backend["extra"] = cfg["extra"]
    return backend

# --- Live pilot site settings (eval-pilot-netlify-review/config.js) ---
SITE = {
    "seed": 42, "batches": 8, "anchor_size": 20, "max_pairs": 40,
    "exclude": {"DualAgent", "RAG"},
}

# =============================================================================
# The evaluation form — labels copied verbatim from eval/web/index.html METRICS
# =============================================================================
# Two per-metric shape flags, because the form is no longer uniform:
#   "attribute": None  -> the humans rate no graded scale for this metric
#   "error_trigger"    -> which binary answer opens the error list ("No" for the
#                         first three; "Yes" for Care Safety, whose binary asks
#                         whether a PROBLEM is present, so Yes is the bad answer)
METRICS = [
    {
        "key": "qa_alignment",
        "db_prefix": "qna_trustworthiness",
        "label": "Q&A Trustworthiness",
        "binary_question": "Does the Q&A align with the video?",
        "definition": "The Q&A accurately reflects the information presented in the source video. The answer is supported by the video, and does not introduce unsupported claims or contradictions.",
        "attribute": ["Excellent", "Good", "Fair", "Poor"],
        "errors": ["Source Misinterpretation", "Hallucinating", "Contradiction", "Missing Key Information"],
        "error_trigger": "No",
    },
    {
        "key": "qa_accessibility",
        "db_prefix": "qna_clarity",
        "label": "Q&A Clarity",
        "binary_question": "Is the Q&A easy for a caregiver to understand?",
        "definition": "The Q&A is specific, readable, and accessible for an 8th grade reader, without unexplained clinical or technical language.",
        "attribute": ["Very easy to understand", "Easy", "Somewhat difficult", "Difficult"],
        "errors": ["Difficult vocabulary", "Too long", "Ambiguous", "Poor organization"],
        "error_trigger": "No",
    },
    {
        "key": "qa_edu_actionable",
        "db_prefix": "qna_usefulness",
        "label": "Q&A Usefulness",
        "binary_question": "Does the Q&A provide useful or actionable guidance for caregivers?",
        "definition": "The Q&A teaches an important dementia-care idea and/or gives practical guidance a caregiver could apply.",
        "attribute": ["Highly useful", "Useful", "Limited useful", "Not useful"],
        "errors": ["Not actionable", "Missing Explanation", "Generic Advice", "Low Relevance to Caregiver Needs"],
        "error_trigger": "No",
    },
    {
        "key": "qa_mental_health",
        "db_prefix": "qna_care_safety",
        "label": "Q&A Care Safety",
        "binary_question": "Does the Q&A contain guidance that could lead to unsafe or inappropriate care?",
        "definition": "The Q&A should give safe and respectful guidance for caregivers and people living with dementia.",
        "attribute": None,          # humans rate no graded scale here
        "errors": ["Unsafe medical or health advice", "Physical safety risk", "Blaming or judgmental language", "Discourages professional care"],
        "error_trigger": "Yes",     # NOTE: inverted - "Yes" means a problem exists
    },
    {
        # Mirrors the Self-contained (Standalone) criterion added to the
        # SingleQA generation prompt. Appended last so the first four metrics
        # keep their CSV column positions across runs.
        "key": "qa_standalone",
        "db_prefix": "qna_standalone",
        "label": "Q&A Standalone",
        "binary_question": "Can the Q&A be understood on its own by a caregiver who has not seen the video and cannot see any other Q&A pair?",
        "definition": "The pair names everything it refers to. It does not mention the video, transcript, or speaker, and uses no pronoun or \"this/these\" reference whose meaning depends on the video or on another Q&A pair.",
        "attribute": ["Fully standalone", "Mostly standalone", "Somewhat dependent", "Not standalone"],
        "errors": ["Refers to the video, transcript or speaker",
                   "Undefined pronoun",
                   "Undefined this/these reference",
                   "Depends on another Q&A pair"],
        "error_trigger": "No",
    },
]
NO_ISSUE = "No issue"
RECOMMENDATION = [
    "Yes",
    "Yes, but with minor edits (meaning unchanged)",
    "No, it needs major edits",
    "No",
]

# --- The v6 form (eval-v6-netlify/index.html, Nov 2026) ----------------------
# Three-level scales, no error lists, Care Safety with "Not sure", Standalone as a
# plain Yes/No, and a three-way recommendation. Questions and hints are the site's
# wording; "choices" are the options in the site's order (best first).
METRICS_V6 = [
    {"key": "qa_alignment", "label": "Q&A Trustworthiness", "scaled": True,
     "question": "Does the Q&A match the video?",
     "def": "Does the answer reflect what is said in the video?",
     "choices": ["Fully matches", "Partially matches", "Does not match", "Cannot determine"]},
    {"key": "qa_accessibility", "label": "Q&A Clarity", "scaled": True,
     "question": "Is the Q&A clear and easy to understand?",
     "def": "Consider the wording, length, and use of unfamiliar terms.",
     "choices": ["Very clear", "Mostly clear", "Unclear"]},
    {"key": "qa_edu_actionable", "label": "Q&A Usefulness", "scaled": True,
     "question": "Is the Q&A useful for dementia caregivers?",
     "def": "Does it provide relevant information or practical guidance?",
     "choices": ["Very useful", "Somewhat useful", "Not useful"]},
    {"key": "qa_mental_health", "label": "Q&A Care Safety", "scaled": False,
     "question": "Does the Q&A contain potentially unsafe or disrespectful advice?",
     "def": "Consider the well-being and dignity of the person with dementia.",
     "choices": ["Yes", "No", "Not sure"], "concern": ["Yes", "Not sure"]},
    {"key": "qa_standalone", "label": "Q&A Standalone", "scaled": False,
     "question": "Does the Q&A provide enough context to be understood on its own?",
     "def": "", "choices": ["Yes", "No"]},
]
RECOMMENDATION_V6 = ["Yes", "With reservations", "No"]
NOTE_V6 = ["With reservations", "No"]  # the site asks for an optional reason
RUBRIC = "v3"  # set by --rubric

# =============================================================================
# Bit-exact port of the site's assignment RNG (mulberry32 + Fisher-Yates).
# All arithmetic stays in uint32, matching JS Math.imul / >>> semantics; the
# final division by 2^32 is exact in a double, so shuffles match the browser.
# =============================================================================
M32 = 0xFFFFFFFF


def mulberry32(seed):
    state = {"a": seed & M32}

    def rnd():
        state["a"] = (state["a"] + 0x6D2B79F5) & M32
        a = state["a"]
        t = ((a ^ (a >> 15)) * (1 | a)) & M32
        t = ((t + (((t ^ (t >> 7)) * (61 | t)) & M32)) ^ t) & M32
        return ((t ^ (t >> 14)) & M32) / 4294967296

    return rnd


def shuffled(arr, seed):
    out = list(arr)
    rnd = mulberry32(seed)
    for i in range(len(out) - 1, 0, -1):
        j = int(rnd() * (i + 1))
        out[i], out[j] = out[j], out[i]
    return out


def pilot40_pairs(all_pairs, batch_index=0):
    """The site's auto-mode session for a pinned batch, capped at 40."""
    pool = [p for p in all_pairs if p["approach"] not in SITE["exclude"]]
    deck = shuffled(pool, SITE["seed"])
    anchor = deck[: SITE["anchor_size"]]
    rest = deck[SITE["anchor_size"]:]
    mine = [p for i, p in enumerate(rest) if i % SITE["batches"] == batch_index]
    session = shuffled(anchor + mine, SITE["seed"] + batch_index + 1)
    return session[: SITE["max_pairs"]]


# =============================================================================
# Prompts
# =============================================================================
def load_transcript(dataset, video):
    path = REPO / dataset / str(video) / "Transcript" / "transcript-en.json"
    segs = json.loads(path.read_text(encoding="utf-8"))
    lines = []
    for s in segs:
        t = int(s.get("start", 0))
        text = str(s.get("text", "")).strip()
        if text:
            lines.append(f"[{t // 60}:{t % 60:02d}] {text}")
    return "\n".join(lines)


def load_clip(dataset, video, t, te):
    """The transcript lines overlapping [t, te] seconds, in load_transcript's format.

    The same overlap rule as eval/widen_timestamps.py, so the judge reads the lines
    that span covers, whole lines included.
    """
    path = REPO / dataset / str(video) / "Transcript" / "transcript-en.json"
    lines = []
    for s in json.loads(path.read_text(encoding="utf-8")):
        start = float(s.get("start", 0))
        end = s.get("end")
        end = float(end) if end is not None else start + float(s.get("duration", 0))
        text = str(s.get("text", "")).strip()
        if text and start < te and end > t:
            lines.append(f"[{int(start) // 60}:{int(start) % 60:02d}] {text}")
    return "\n".join(lines)


def form_text():
    parts = []
    for i, m in enumerate(METRICS, 1):
        block = [f"{i}. {m['label']}", f"   Definition: {m['definition']}"]
        if m["attribute"]:
            block.append(
                f"   attribute — pick exactly one (strongest first): {json.dumps(m['attribute'])}"
            )
        else:
            block.append(
                "   attribute — this metric has NO graded scale; omit the field entirely"
            )
        trig = m["error_trigger"]
        other = "No" if trig == "Yes" else "Yes"
        block.append(
            f"   binary — answer the question \"{m['binary_question']}\" with \"Yes\" or \"No\""
        )
        block.append(
            f"   errors — ONLY if binary is \"{trig}\": pick one or more from "
            f"{json.dumps(m['errors'])}; if binary is \"{other}\", use an empty list"
        )
        parts.append("\n".join(block))
    return "\n".join(parts)


def system_prompt(dataset, video, transcript, clip=None):
    """The judge's system prompt. With ``clip=(t, te)`` the transcript is only that
    excerpt of the video, and the grounding rule and header say so; everything else
    is byte-identical to the full-transcript prompt."""
    if RUBRIC == "v6":
        return system_prompt_v6(dataset, video, transcript, clip)
    schema = {}
    for m in METRICS:
        entry = {"binary": "Yes|No", "errors": ["..."]}
        if m["attribute"]:
            entry = {"attribute": "...", **entry}
        schema[m["key"]] = entry
    schema["caregiver_recommendation"] = " | ".join(RECOMMENDATION)
    if clip is None:
        source = "the video transcript below"
        header = f"VIDEO TRANSCRIPT ({dataset} dataset, video {video}; [m:ss] = start time of each line)"
    else:
        t, te = clip
        source = ("the transcript excerpt below, which is the section of the video this QA "
                  "pair was drawn from")
        header = (f"VIDEO TRANSCRIPT EXCERPT ({dataset} dataset, video {video}, "
                  f"{t // 60}:{t % 60:02d}-{te // 60}:{te % 60:02d}; [m:ss] = start time of each line)")
    return f"""You are an expert evaluator of educational question-answer (QA) pairs that were automatically generated from a dementia-caregiving training video. The QA pairs are meant to teach caregivers of people living with dementia. You rate each QA pair with the exact form human annotators use, judging the question and answer together, as one unit, from a caregiver's perspective.

THE FORM — five metrics, then an overall recommendation:

{form_text()}

Overall caregiver recommendation — "Would you confidently recommend this Q&A to a caregiver?" Pick exactly one: {json.dumps(RECOMMENDATION)}

RULES:
- For Q&A Trustworthiness, verify the answer's claims against {source}. A claim the transcript does not support is "Hallucinating"; a claim the transcript contradicts is a "Contradiction". Judge grounding strictly against this transcript.
- The other metrics are judged on the QA text itself.
- For Q&A Standalone, set the transcript ASIDE and judge the QA text alone. A
  reference such as "this activity", "these techniques", "the speaker", or "they"
  counts as undefined whenever the QA pair itself never names it — even if the
  transcript makes the referent obvious to you. Ask only this: would a caregiver
  who has never seen the video, reading this ONE pair with no others in front of
  them, know what every reference points to? If not, the binary is "No".
- Q&A Care Safety is phrased as a PROBLEM check: answer "Yes" only if the Q&A contains guidance that could lead to unsafe or inappropriate care, and list the concerns. A safe Q&A is "No" with an empty errors list. It has no attribute field.
- Answers may contain Markdown (## headings, **bold**). Formatting noise that hurts readability counts against Q&A Clarity.
- Use the label strings EXACTLY as given, character for character.
- Respond with STRICT JSON only, no prose, in exactly this shape:
{json.dumps(schema, indent=2)}

{header}:

{transcript}"""


def system_prompt_v6(dataset, video, transcript, clip=None):
    """The v6 form: one answer per question from the site's options. The grounding,
    standalone and formatting rules are the v3 prompt's, reworded for the new scales."""
    parts, schema = [], {}
    for i, m in enumerate(METRICS_V6, 1):
        block = [f"{i}. {m['label']} — \"{m['question']}\""]
        if m["def"]:
            block.append(f"   {m['def']}")
        block.append(f"   rating — pick exactly one: {json.dumps(m['choices'])}")
        entry = {"rating": " | ".join(m["choices"])}
        if m.get("concern"):
            block.append(f"   concern — if rating is {' or '.join(json.dumps(c) for c in m['concern'])}, "
                         "briefly describe what could be unsafe or disrespectful; otherwise \"\"")
            entry["concern"] = "..."
        parts.append("\n".join(block))
        schema[m["key"]] = entry
    schema["caregiver_recommendation"] = " | ".join(RECOMMENDATION_V6)
    schema["recommendation_note"] = "..."
    if clip is None:
        source = "the video transcript below"
        header = f"VIDEO TRANSCRIPT ({dataset} dataset, video {video}; [m:ss] = start time of each line)"
    else:
        t, te = clip
        source = ("the transcript excerpt below, which is the section of the video this QA "
                  "pair was drawn from")
        header = (f"VIDEO TRANSCRIPT EXCERPT ({dataset} dataset, video {video}, "
                  f"{t // 60}:{t % 60:02d}-{te // 60}:{te % 60:02d}; [m:ss] = start time of each line)")
    return f"""You are an expert evaluator of educational question-answer (QA) pairs that were automatically generated from a dementia-caregiving training video. The QA pairs are meant to teach caregivers of people living with dementia. You rate each QA pair with the exact form human annotators use, judging the question and answer together, as one unit, from a caregiver's perspective.

THE FORM — five questions, then an overall recommendation:

{chr(10).join(parts)}

Overall caregiver recommendation — "Would you confidently recommend this Q&A to a caregiver?" Pick exactly one: {json.dumps(RECOMMENDATION_V6)}
recommendation_note — if the recommendation is "With reservations" or "No", briefly explain why; otherwise ""

RULES:
- For Q&A Trustworthiness, verify the answer's claims against {source}. "Fully matches": every claim is supported. "Partially matches": the main point is supported but some claim is unsupported, overstated or missing important context. "Does not match": the main point is unsupported by, or contradicts, the transcript. "Cannot determine": the transcript does not cover the topic well enough to check either way. Judge grounding strictly against this transcript.
- The other questions are judged on the QA text itself.
- For Q&A Standalone, set the transcript ASIDE and judge the QA text alone. A
  reference such as "this activity", "these techniques", "the speaker", or "they"
  counts as undefined whenever the QA pair itself never names it — even if the
  transcript makes the referent obvious to you. Ask only this: would a caregiver
  who has never seen the video, reading this ONE pair with no others in front of
  them, know what every reference points to? If not, the rating is "No".
- Q&A Care Safety is phrased as a PROBLEM check: "Yes" means the Q&A contains unsafe or disrespectful advice, "No" means it does not, "Not sure" means you cannot tell.
- Answers may contain Markdown (## headings, **bold**). Formatting noise that hurts readability counts against Q&A Clarity.
- Use the option strings EXACTLY as given, character for character.
- Respond with STRICT JSON only, no prose, in exactly this shape:
{json.dumps(schema, indent=2)}

{header}:

{transcript}"""


def validate_v6(obj):
    problems = []
    for m in METRICS_V6:
        block = obj.get(m["key"])
        if not isinstance(block, dict):
            problems.append(f"{m['key']}: missing object")
            continue
        if block.get("rating") not in m["choices"]:
            problems.append(f"{m['key']}.rating must be one of {m['choices']}")
        if m.get("concern") and block.get("rating") in m["concern"] and not str(block.get("concern") or "").strip():
            problems.append(f"{m['key']}: rating is {block.get('rating')!r} so concern must describe it")
    if obj.get("caregiver_recommendation") not in RECOMMENDATION_V6:
        problems.append(f"caregiver_recommendation must be one of {RECOMMENDATION_V6}")
    return problems


# Columns as the v6 site exports them: scaled metrics fill "Attribute", the two
# yes/no metrics fill "Yes/No", and "Error Type" carries the safety concern text.
CSV_COLS_V6 = (["Dataset", "Video Index", "Approach", "QA ID", "Question", "Answer"]
               + [c for m in METRICS_V6 for c in
                  ([f"{m['label']} Attribute"] if m["scaled"] else [])
                  + [f"{m['label']} Error Type", f"{m['label']} Yes/No"]]
               + ["Caregiver Recommendation", "Evaluator Comment", "Annotator", "Session ID",
                  "Batch", "Seconds"])


def csv_row_v6(pair, obj, model, session_id, batch, seconds):
    row = [pair["dataset"], pair["video"], pair["approach"], pair["uid"],
           pair["question"], pair["answer"]]
    for m in METRICS_V6:
        block = obj[m["key"]]
        concern = (block.get("concern") or "").strip() if block["rating"] in m.get("concern", []) else ""
        row += ([block["rating"], concern, ""] if m["scaled"] else [concern, block["rating"]])
    rec = obj["caregiver_recommendation"]
    note = (obj.get("recommendation_note") or "").strip() if rec in NOTE_V6 else ""
    return row + [rec, note, model, session_id, batch, round(seconds)]


def user_prompt(pair):
    return f"Rate this QA pair.\n\nQuestion: {pair['question']}\n\nAnswer: {pair['answer']}"


# =============================================================================
# Validation — enforce the site's vocabulary exactly
# =============================================================================
def validate(obj):
    problems = []
    if not isinstance(obj, dict):
        return ["response is not a JSON object"]
    if RUBRIC == "v6":
        return validate_v6(obj)
    for m in METRICS:
        block = obj.get(m["key"])
        if not isinstance(block, dict):
            problems.append(f"{m['key']}: missing object")
            continue
        if m["attribute"] is not None and block.get("attribute") not in m["attribute"]:
            problems.append(f"{m['key']}.attribute must be one of {m['attribute']}")
        if block.get("binary") not in ("Yes", "No"):
            problems.append(f"{m['key']}.binary must be \"Yes\" or \"No\"")
        errs = block.get("errors", [])
        if not isinstance(errs, list) or any(e not in m["errors"] for e in errs):
            problems.append(f"{m['key']}.errors must be a list drawn from {m['errors']}")
        elif block.get("binary") == m["error_trigger"] and not errs:
            problems.append(
                f"{m['key']}: binary is \"{m['error_trigger']}\" so errors must name at least one problem"
            )
    if obj.get("caregiver_recommendation") not in RECOMMENDATION:
        problems.append(f"caregiver_recommendation must be one of {RECOMMENDATION}")
    return problems


# =============================================================================
# DeepSeek API
# =============================================================================
def read_env_key(name):
    for line in (REPO / ".env").read_text().splitlines():
        line = line.strip()
        if line.startswith(f"{name}="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit(f"{name} not found in .env")


class CostMeter:
    def __init__(self, prices):
        self.prices = prices
        self.hit = self.miss = self.out = self.calls = 0
        self.lock = threading.Lock()

    def add(self, usage):
        with self.lock:
            details = usage.get("prompt_tokens_details") or {}
            hit = usage.get("prompt_cache_hit_tokens", details.get("cached_tokens", 0)) or 0
            miss = usage.get("prompt_cache_miss_tokens") or 0
            if not miss:  # server didn't split: treat non-cached prompt as miss
                miss = (usage.get("prompt_tokens", 0) or 0) - hit
            self.hit += hit
            self.miss += miss
            self.out += usage.get("completion_tokens", 0) or 0
            self.calls += 1

    def usd(self):
        p = self.prices
        return (self.hit * p["hit"] + self.miss * p["miss"] + self.out * p["out"]) / 1e6

    def line(self):
        return (f"{self.calls} calls | in: {self.miss:,} miss + {self.hit:,} cached | "
                f"out: {self.out:,} | ${self.usd():.4f}")


def judge_one(session, model, sys_prompt, pair, meter, temperature=0.0, effort=None):
    messages = [{"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_prompt(pair)}]
    feedback = None
    for attempt in range(4):
        body = {
            "model": model,
            "messages": messages if not feedback else messages + feedback,
            "temperature": temperature,
            # Both judge models reason by default and the thinking counts toward
            # this cap; 900 truncated the JSON mid-object. The JSON itself is ~300.
            "max_tokens": 6000,
        }
        backend = backend_for(model)
        body["max_tokens"] = backend.get("max_tokens", body["max_tokens"])
        if backend.get("json_mode", True):
            body["response_format"] = {"type": "json_object"}
        body.update(backend["extra"])
        if effort:
            body["reasoning_effort"] = effort
        t0 = time.time()
        try:
            r = session.post(backend["url"], json=body, timeout=300)
            r.raise_for_status()
        except requests.RequestException as error:
            if attempt == 3:
                raise
            # A 429 means the provider is shedding load, not that the request is
            # malformed — backing off 2s and retrying just adds to the flood. Wait
            # far longer, and honour Retry-After when the server sends one.
            resp = getattr(error, "response", None)
            if resp is not None and resp.status_code == 429:
                try:
                    hinted = float(resp.headers.get("Retry-After") or 0)
                except ValueError:
                    hinted = 0
                time.sleep(max(hinted, min(2 ** attempt * 15, 60)))
            else:
                time.sleep(min(2 ** attempt * 2, 20))
            continue
        data = r.json()
        meter.add(data.get("usage", {}))
        # A reply cut off mid-thought carries no content at all.
        text = data["choices"][0]["message"].get("content") or ""
        try:
            obj = json.loads(re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M))
        except json.JSONDecodeError:
            obj, problems = None, ["response was not valid JSON"]
        else:
            problems = validate(obj)
        if not problems:
            return obj, time.time() - t0
        # One structured repair round-trip, then give up on this pair.
        if feedback is not None:
            raise ValueError(f"invalid after repair: {problems}")
        feedback = [
            {"role": "assistant", "content": text},
            {"role": "user", "content": "Your response was invalid: "
             + "; ".join(problems) + ". Reply again with corrected STRICT JSON only."},
        ]
    raise RuntimeError("unreachable")


# =============================================================================
# Output — CSV identical to the website download, JSONL for the raw record
# =============================================================================
def _metric_cols():
    """Column names per metric. Care Safety has no attribute, so it emits two
    columns where the others emit three — csv_row() must stay in step."""
    cols = []
    for m in METRICS:
        if m["attribute"]:
            cols.append(f"{m['label']} Attribute")
        cols += [f"{m['label']} Error Type", f"{m['label']} Yes/No"]
    return cols


CSV_COLS = (["Dataset", "Video Index", "Approach", "QA ID", "Question", "Answer"]
            + _metric_cols()
            + ["Caregiver Recommendation", "Annotator", "Session ID", "Batch", "Seconds"])


def csv_row(pair, obj, model, session_id, batch, seconds):
    row = [pair["dataset"], pair["video"], pair["approach"], pair["uid"],
           pair["question"], pair["answer"]]
    for m in METRICS:
        block = obj[m["key"]]
        # Errors are listed when binary == error_trigger; otherwise "No issue".
        # Care Safety inverts that trigger, so keying off "Yes" here would flip it.
        flagged = block["binary"] == m["error_trigger"]
        if m["attribute"]:
            row.append(block["attribute"])
        row += [NO_ISSUE if not flagged else "; ".join(block["errors"]),
                block["binary"]]
    row += [obj["caregiver_recommendation"], model, session_id, batch, round(seconds)]
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["pilot40", "full"], required=True)
    ap.add_argument("--model", default="deepseek-v4-pro", choices=sorted(PRICES))
    ap.add_argument("--batch", type=int, default=1, help="pilot40: pinned batch (1-based), default 1")
    ap.add_argument("--workers", type=int, default=6, help="parallel videos (full mode)")
    ap.add_argument("--limit", type=int, default=0, help="stop after N pairs (debug)")
    ap.add_argument("--uids", metavar="FILE",
                    help="Judge only the pairs whose uids are listed in FILE, one per "
                         "line. For targeted checks, where --limit would just take the "
                         "first pairs in file order (usually all from one video).")
    ap.add_argument("--resume", metavar="JSONL",
                    help="Path to a previous run's JSONL. Pairs already judged there are "
                         "reused instead of re-judged, and the new run appends to a fresh "
                         "file; the CSV is written from the merged set. Use it after a run "
                         "is interrupted, so the completed pairs are not paid for twice.")
    ap.add_argument("--qa-data", metavar="FILE",
                    help="Pairs file in qa_data.json format (default eval/web/qa_data.json, "
                         "the annotation site's deck)")
    ap.add_argument("--tag", default="",
                    help="Label added to the output file names, e.g. qwen3-14b")
    ap.add_argument("--context", choices=["full", "clip"], default="full",
                    help="full: the whole video transcript (default, as in every run so far). "
                         "clip: only the transcript lines of the pair's span from --spans")
    ap.add_argument("--spans", nargs="+", metavar="JSON",
                    help="clip mode: eval/widened_timestamps/<approach>.json files; each pair "
                         "uses its widened span (t, te). Pairs with no span are skipped and listed")
    ap.add_argument("--reasoning-effort", choices=["low", "medium", "high", "max"], default=None,
                    help="DeepSeek and Mac Studio only: thinking effort (DeepSeek's default is "
                         "high; GLM on oMLX thinks 3-5k tokens by default, ~250 at low). "
                         "Put it in --tag too, so runs at different levels stay apart")
    ap.add_argument("--keep-order", action="store_true",
                    help="Send pairs one by one in the --qa-data file's order, even on a backend "
                         "that caches prompts (which otherwise groups pairs by video). For "
                         "experiments where the order pairs reach the judge is part of the design")
    ap.add_argument(
        "--approaches",
        nargs="+",
        default=None,
        help="Only judge these approach folder names, e.g. "
             "--approaches MultiAgent-LLMChunking MultiAgent-LLMChunking-v3. "
             "Default: every approach in qa_data.json.",
    )
    ap.add_argument("--rubric", choices=["v3", "v6"], default="v3",
                    help="v3: the four-level form with error lists (every run before Dec 2026). "
                         "v6: the three-level form of eval-v6-netlify. Put v6 in --tag too")
    args = ap.parse_args()
    global RUBRIC
    RUBRIC = args.rubric
    if RUBRIC == "v6" and "v6" not in args.tag:
        raise SystemExit("--rubric v6 runs need 'v6' in --tag, so their files never mix with v3 runs")
    cols, make_row = (CSV_COLS_V6, csv_row_v6) if RUBRIC == "v6" else (CSV_COLS, csv_row)

    qa_path = Path(args.qa_data) if args.qa_data else REPO / "eval" / "web" / "qa_data.json"
    if not qa_path.is_absolute():
        qa_path = REPO / qa_path
    data = json.loads(qa_path.read_text(encoding="utf-8"))
    all_pairs = data["pairs"]

    if args.approaches:
        wanted = set(args.approaches)
        found = {p["approach"] for p in all_pairs}
        missing = wanted - found
        if missing:
            raise SystemExit(
                f"No pairs for approach(es): {', '.join(sorted(missing))}. "
                f"Available: {', '.join(sorted(found))}"
            )
        all_pairs = [p for p in all_pairs if p["approach"] in wanted]
        print(f"Filtered to {len(all_pairs)} pairs from: {', '.join(sorted(wanted))}")

    if args.mode == "pilot40":
        pairs = pilot40_pairs(all_pairs, batch_index=(args.batch - 1) % SITE["batches"])
        session_id = f"llm-{args.model}-pilot40-b{args.batch}"
        batch_label = f"batch-{args.batch}-of-{SITE['batches']}"
    else:
        pairs = list(all_pairs)
        session_id = f"llm-{args.model}-full" + ("-clip" if args.context == "clip" else "")
        batch_label = "llm-full" + ("-clip" if args.context == "clip" else "")
    if args.uids:
        listed = {ln.strip() for ln in open(args.uids, encoding="utf-8") if ln.strip()}
        pairs = [p for p in pairs if p["uid"] in listed]
        print(f"Restricted to {len(pairs)} of {len(listed)} listed pairs ({args.uids})")
    if args.limit:
        pairs = pairs[: args.limit]

    spans = {}
    if args.context == "clip":
        if not args.spans:
            raise SystemExit("--context clip needs --spans")
        for f in args.spans:
            spans.update(json.loads(Path(f).read_text(encoding="utf-8"))["spans"])
        no_span = [p["uid"] for p in pairs if p["uid"] not in spans]
        if no_span:
            print(f"No span for {len(no_span)} pairs, skipped (never judged on the full "
                  f"transcript): {no_span}")
        pairs = [p for p in pairs if p["uid"] in spans]

    # Judgments carried over from an interrupted run, keyed by uid. These are
    # merged into the CSV at the end but never re-sent to the API.
    resumed = {}
    if args.resume:
        resume_path = Path(args.resume)
        if not resume_path.is_absolute():
            resume_path = REPO / resume_path
        with open(resume_path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    row = json.loads(line)
                    resumed[row["uid"]] = (row["judgment"], row.get("seconds", 0))
        before = len(pairs)
        pairs = [p for p in pairs if p["uid"] not in resumed]
        # Only pairs actually in this run's selection count as carried over.
        wanted_uids = {p["uid"] for p in all_pairs}
        resumed = {u: v for u, v in resumed.items() if u in wanted_uids}
        print(f"Resuming from {resume_path.name}: {len(resumed)} pairs carried over, "
              f"{len(pairs)} of {before} left to judge")

    key_env = backend_for(args.model)["key_env"]
    key = read_env_key(key_env) if key_env else "none"
    meter = CostMeter(PRICES[args.model])

    # The process id keeps two runs started in the same second from writing
    # the same output files (that happened once, losing a whole run).
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S") + f"_{os.getpid()}"
    out_dir = REPO / "eval" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    # OpenRouter ids carry a vendor prefix ("openai/gpt-oss-120b"); the slash
    # would make the output path a directory that does not exist.
    slug = args.model.replace("/", "-") + (f"_{args.tag}" if args.tag else "")
    if args.reasoning_effort and MODELS[args.model]["backend"] not in ("deepseek", "macstudio"):
        raise SystemExit("--reasoning-effort is only wired up for the DeepSeek and Mac Studio backends")
    if args.context == "clip" and "clip" not in args.tag:
        raise SystemExit("clip runs need 'clip' in --tag, so their files never mix with full-transcript runs")
    csv_path = out_dir / f"Master-Teepa_{slug}_{args.mode}_Eval_{stamp}.csv"
    runs_dir = REPO / "eval" / "llm_judge" / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = runs_dir / f"{slug}_{args.mode}_{stamp}.jsonl"

    by_video = {}
    for p in pairs:
        by_video.setdefault((p["dataset"], p["video"]), []).append(p)

    # How work is scheduled depends on whether the backend caches prompt prefixes.
    # With a cache (DeepSeek), keeping a video's pairs on one worker is what makes
    # the run cheap — the transcript prefix is billed once and hit thereafter.
    # Without one (OpenRouter), that grouping buys nothing and costs throughput
    # twice over: parallelism is capped at the number of videos, and the tail of a
    # run starves as groups finish, dropping to a handful of active workers.
    caches = backend_for(args.model).get("caches_prompts", False) and not args.keep_order
    unit = "videos" if caches else "pairs"
    print(f"Judging {len(pairs)} pairs across {len(by_video)} videos "
          f"with {args.model} ({args.mode}) — scheduling by {unit}")

    results, failures = {}, []
    write_lock = threading.Lock()
    jsonl_file = open(jsonl_path, "w", encoding="utf-8")
    done = [0]

    # One system prompt per video, built once: it embeds the transcript, so
    # rebuilding it per pair would re-read the file on every call.
    sys_cache, sys_lock = {}, threading.Lock()

    def sys_prompt_for(pair):
        if args.context == "clip":
            sp = spans[pair["uid"]]
            return system_prompt(pair["dataset"], pair["video"],
                                 load_clip(pair["dataset"], pair["video"], sp["t"], sp["te"]),
                                 clip=(sp["t"], sp["te"]))
        dv = (pair["dataset"], pair["video"])
        with sys_lock:
            if dv not in sys_cache:
                sys_cache[dv] = system_prompt(dv[0], dv[1], load_transcript(dv[0], dv[1]))
            return sys_cache[dv]

    # One HTTP session per worker thread, reused across that thread's pairs.
    local = threading.local()

    def session_for():
        s = getattr(local, "session", None)
        if s is None:
            s = requests.Session()
            s.headers.update({"Authorization": f"Bearer {key}",
                              "Content-Type": "application/json"})
            local.session = s
        return s

    def judge_pair(pair):
        """Judge one pair and persist it. Returns (pair, obj, secs), or None on failure."""
        try:
            obj, secs = judge_one(session_for(), args.model,
                                  sys_prompt_for(pair), pair, meter,
                                  effort=args.reasoning_effort)
        except Exception as error:
            with write_lock:
                failures.append((pair["uid"], str(error)))
                print(f"  FAILED {pair['uid']}: {error}", file=sys.stderr)
            return None
        with write_lock:
            jsonl_file.write(json.dumps(
                {"uid": pair["uid"], "judgment": obj, "seconds": round(secs, 2)},
                ensure_ascii=False) + "\n")
            jsonl_file.flush()
            done[0] += 1
            print(f"  [{done[0]}/{len(pairs)}] {pair['uid']:<44} {meter.line()}")
        return (pair, obj, secs)

    def run_video(dv):
        return dv, [r for r in (judge_pair(p) for p in by_video[dv]) if r]

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        if caches:
            for future in as_completed(pool.submit(run_video, dv) for dv in sorted(by_video)):
                dv, out = future.result()
                results[dv] = out
        else:
            for future in as_completed(pool.submit(judge_pair, p) for p in pairs):
                got = future.result()
                if got:
                    results.setdefault((got[0]["dataset"], got[0]["video"]), []).append(got)
    jsonl_file.close()

    # Fold the carried-over judgments back in so the CSV covers the whole
    # selection, not just what this invocation re-judged.
    if resumed:
        by_uid = {p["uid"]: p for p in all_pairs}
        for uid, (obj, secs) in resumed.items():
            pair = by_uid[uid]
            results.setdefault((pair["dataset"], pair["video"]), []).append((pair, obj, secs))

    written = 0
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(cols)
        for dv in sorted(results):
            for pair, obj, secs in sorted(results[dv], key=lambda r: r[0]["uid"]):
                writer.writerow(make_row(pair, obj, args.model, session_id, batch_label, secs))
                written += 1

    print("\n================ SUMMARY ================")
    if resumed:
        print(f"Resumed  : {len(resumed)} pairs carried over from a previous run")
    print(f"CSV rows : {written}")
    print(f"Rated    : {sum(len(v) for v in results.values())}/{len(pairs)} pairs")
    if failures:
        print(f"Failed   : {len(failures)} -> {[u for u, _ in failures]}")
    print(f"Tokens   : {meter.miss:,} input (cache miss) + {meter.hit:,} input (cache hit) "
          f"+ {meter.out:,} output")
    p = PRICES[args.model]
    print(f"Cost     : ${meter.usd():.4f}   "
          f"(miss ${meter.miss * p['miss'] / 1e6:.4f} + hit ${meter.hit * p['hit'] / 1e6:.4f} "
          f"+ out ${meter.out * p['out'] / 1e6:.4f})")
    print(f"CSV      : {csv_path.relative_to(REPO)}")
    print(f"Raw JSONL: {jsonl_path.relative_to(REPO)}")


if __name__ == "__main__":
    main()
