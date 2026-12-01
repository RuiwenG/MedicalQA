# Widened timestamps: SingleAgent-qwen3.8-max-v3

Encoder `sentence-transformers/all-mpnet-base-v2`; context ±7.5s per line; growth while similarity ≥ max(0.3, 0.85 × anchor) and span ≤ 120s; no minimum length.

Methods: 804 kept, 256 grown (of 1060).

| Set | Pairs | Median before | Median after | <10s before | <10s after | Longest after | Clip similarity before | after | Similarity dropped >0.05 |
|---|---|---|---|---|---|---|---|---|---|
| All | 1060 | 37s | 46s | 2% | 0% | 302s | 0.499 | 0.504 | 15% |
| Master | 99 | 44s | 52s | 2% | 0% | 150s | 0.470 | 0.467 | 11% |
| Teepa | 127 | 51s | 62s | 0% | 0% | 302s | 0.484 | 0.487 | 16% |
| FTD | 52 | 44s | 54s | 2% | 0% | 277s | 0.586 | 0.593 | 10% |
| GEMS | 22 | 40s | 46s | 0% | 0% | 81s | 0.406 | 0.406 | 32% |
| ODJ | 237 | 52s | 57s | 0% | 0% | 294s | 0.528 | 0.539 | 12% |
| SUP | 523 | 30s | 37s | 2% | 0% | 213s | 0.490 | 0.495 | 17% |

Span length after, percentiles: p10 23s, p25 32s, p50 46s, p75 67s, p90 92s
