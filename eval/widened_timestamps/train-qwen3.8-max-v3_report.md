# Widened timestamps: train-qwen3.8-max-v3

Encoder `sentence-transformers/all-mpnet-base-v2`; context ±7.5s per line; growth while similarity ≥ max(0.3, 0.85 × anchor) and span ≤ 120s; no minimum length.

Methods: 6425 kept, 2104 grown (of 8529).

| Set | Pairs | Median before | Median after | <10s before | <10s after | Longest after | Clip similarity before | after | Similarity dropped >0.05 |
|---|---|---|---|---|---|---|---|---|---|
| All | 8529 | 43s | 51s | 1% | 0% | 2441s | 0.508 | 0.518 | 13% |
| Train | 8529 | 43s | 51s | 1% | 0% | 2441s | 0.508 | 0.518 | 13% |

Span length after, percentiles: p10 26s, p25 36s, p50 51s, p75 72s, p90 99s
