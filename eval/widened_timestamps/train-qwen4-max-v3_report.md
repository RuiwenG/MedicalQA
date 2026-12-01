# Widened timestamps: train-qwen4-max-v3

Encoder `sentence-transformers/all-mpnet-base-v2`; context ±7.5s per line; growth while similarity ≥ max(0.3, 0.85 × anchor) and span ≤ 120s; no minimum length.

Methods: 6799 kept, 1645 grown (of 8444).

| Set | Pairs | Median before | Median after | <10s before | <10s after | Longest after | Clip similarity before | after | Similarity dropped >0.05 |
|---|---|---|---|---|---|---|---|---|---|
| All | 8444 | 56s | 62s | 0% | 0% | 788s | 0.531 | 0.539 | 12% |
| Train | 8444 | 56s | 62s | 0% | 0% | 788s | 0.531 | 0.539 | 12% |

Span length after, percentiles: p10 33s, p25 45s, p50 62s, p75 87s, p90 115s
