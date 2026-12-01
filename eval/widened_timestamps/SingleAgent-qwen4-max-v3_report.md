# Widened timestamps: SingleAgent-qwen4-max-v3

Encoder `sentence-transformers/all-mpnet-base-v2`; context ±7.5s per line; growth while similarity ≥ max(0.3, 0.85 × anchor) and span ≤ 120s; no minimum length.

Methods: 905 kept, 195 grown (of 1100).

| Set | Pairs | Median before | Median after | <10s before | <10s after | Longest after | Clip similarity before | after | Similarity dropped >0.05 |
|---|---|---|---|---|---|---|---|---|---|
| All | 1100 | 52s | 58s | 0% | 0% | 294s | 0.526 | 0.528 | 12% |
| Master | 99 | 61s | 68s | 0% | 0% | 199s | 0.479 | 0.475 | 14% |
| Teepa | 127 | 64s | 72s | 0% | 0% | 294s | 0.506 | 0.513 | 12% |
| FTD | 52 | 66s | 72s | 0% | 0% | 277s | 0.615 | 0.630 | 6% |
| GEMS | 22 | 59s | 62s | 5% | 0% | 95s | 0.448 | 0.466 | 9% |
| ODJ | 236 | 64s | 70s | 0% | 0% | 294s | 0.565 | 0.568 | 11% |
| SUP | 564 | 44s | 49s | 0% | 0% | 267s | 0.517 | 0.518 | 13% |

Span length after, percentiles: p10 30s, p25 40s, p50 58s, p75 82s, p90 108s
