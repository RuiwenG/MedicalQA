# Widened timestamps: SingleAgent-kimi-k3.1-pro-v3

Encoder `sentence-transformers/all-mpnet-base-v2`; context ±7.5s per line; growth while similarity ≥ max(0.3, 0.85 × anchor) and span ≤ 120s; no minimum length.

Methods: 885 kept, 175 grown (of 1060).

| Set | Pairs | Median before | Median after | <10s before | <10s after | Longest after | Clip similarity before | after | Similarity dropped >0.05 |
|---|---|---|---|---|---|---|---|---|---|
| All | 1060 | 59s | 66s | 0% | 0% | 297s | 0.538 | 0.541 | 13% |
| Master | 99 | 73s | 82s | 0% | 0% | 186s | 0.484 | 0.473 | 11% |
| Teepa | 124 | 57s | 65s | 1% | 0% | 295s | 0.515 | 0.515 | 19% |
| FTD | 52 | 68s | 70s | 0% | 0% | 279s | 0.608 | 0.621 | 6% |
| GEMS | 22 | 64s | 68s | 0% | 0% | 154s | 0.529 | 0.534 | 18% |
| ODJ | 237 | 65s | 73s | 0% | 0% | 297s | 0.537 | 0.552 | 8% |
| SUP | 526 | 53s | 59s | 0% | 0% | 257s | 0.547 | 0.547 | 15% |

Span length after, percentiles: p10 32s, p25 46s, p50 66s, p75 93s, p90 125s
