# Findings log

Things that broke or surprised us, what we did, and what they teach. Each
one is a ready-made interview story. Newest first.

## 2026-11-24 — Sufficiency gate: Decisions can tell "enough" from "not enough" (AUROC 0.94)

`scripts/test_sufficiency.py`. Per dev question, the reranker orders the
frozen 50 pages. Decisions answers one `noul` question about a whole set of
5 passages ("Do these passages, taken together, contain the information
needed to answer the question? Answer yes only if the question could be fully
answered from them alone."), asked of two sets: the reranker's top 5 (gold
present 47/51) and ranks 11–15 (gold present 4/51, a deliberate weak set
that supplies negatives). Label = a gold page is in the set. Wording fixed
before results; one run.

- **AUROC 0.94** over 102 sets: the probability separates good sets from
  bad ones very well.
- Median probability: top-5 with gold **0.92**; ranks 11–15 without gold
  **0.11**. Top-5 *without* gold (n=4) is 0.64, so it is unsure exactly
  where it should be.

| Threshold | Says "enough", right page there (of 51) | Says "enough", page missing (of 51) |
|---|---|---|
| 0.3 | 46 | 9 |
| 0.5 | 42 | 8 |
| **0.7** | **37** | **2** |
| 0.9 | 30 | 1 |

- Trade-off: a wrong "enough" lets the agent answer from the wrong pages
  (dangerous). A wrong "not enough" only triggers a re-search or abstain
  (costs time). At 0.7: 2/51 dangerous, 14/51 unnecessary retries.
- Cost $0.043 for 102 calls (5 passages each, ~4.2K tokens); speed median
  **0.3 s**, slowest 4.6 s.
- Caveat: "gold page present" is a proxy. A set can answer from a repeated
  number on another page, and multi-page questions may need more than one
  page, so some "errors" may not be real.
- This is the job the reranker can't do: its logits have no meaningful
  cut-off.

## 2026-11-24 — Ranking showdown: Decisions API vs Nemotron reranker (tie at top-5, Decisions better at #1)

Both rankers re-sorted the **same frozen 50 pages** per dev question
(`scripts/freeze_candidates.py`, `scripts/compare_rankers.py`). Decisions
used one call per question: question + 50 labelled passages, one `noul`
question per passage ("Does passage [Pn] contain information needed to
answer the question?"), sorted by probability. Text only for both. One run,
wording fixed before results. The gold page was in the pile for 49/51.

| Ranker | Top1 | Top3 | Top5 | Top10 | Top20 |
|---|---|---|---|---|---|
| Search order (no rerank) | 22% | 51% | 67% | 84% | 96% |
| Nemotron rerank-8b | 59% | **88%** | **92%** | 94% | 96% |
| Decisions API | **69%** | 86% | **92%** | **96%** | 96% |

- **Head to head:** Decisions ranked the gold page higher on 12 questions,
  the reranker on 7, with 32 ties. Sign test p = 0.36, so this is **not a
  clear win** on 51 questions.
- **Speed:** Decisions median **0.7 s** (slowest 16 s) vs reranker median
  2.0 s (slowest 6.7 s). A one-off smoke call took 6.1 s.
- **Cost:** Decisions **$0.235 actually billed** for 51 questions (~$0.0046
  per question, 2.35M tokens). The reranker would be $0.113 at its list
  price; we paid $0 on the NIM free tier.
- **Calibration (Decisions only; the reranker gives uncalibrated logits):**
  ECE 0.163. Pages it rated 0.9+ were the marked gold page 68% of the time;
  0.7–0.9 → 19%; 0.5–0.7 → 8%; below 0.3 → ~0%. So it's **overconfident in
  the middle range**, but low scores are very reliable "not relevant"
  signals. Caveat: FinanceBench marks one or two gold pages, while filings
  often repeat a number elsewhere, so some "wrong" high-probability pages may
  really contain the answer. This ECE is a pessimistic estimate.
- **Takeaway:** as a pure ranker, Decisions ties a dedicated reranker at
  top-5 and leads at #1, is faster at the median, and costs about 2x the
  reranker's list price. Its real edge has to come from the
  probability-driven jobs (enough-evidence, abstain), which the next tests
  measure.

## 2026-11-24 — A bigger rerank pile (top 100) and more parallelism didn't help

Same pipeline (small rewriter, F, no company filter), 51 dev questions.

| Pile to reranker | How | Recall@5 | @20 | @50 | @100 | Rerank wall time (median) |
|---|---|---|---|---|---|---|
| Top 50 | 1 call | 92% | 98% | 98% | – | ~2 s |
| Top 100 | 2 × 50 in parallel (asyncio) | 92% | 98% | 98% | 98% | 3.3 s (slowest 11 s) |

- Doubling the pile rescued nothing: the one page missing from the top 50 is
  also missing from the top 100. That miss has to be fixed at search time
  (or by the agent's retry loop), not by a bigger pile.
- It doubled reranker tokens (~87K per question vs ~40K) and added about
  1.3 s.
- Parallel calls really do overlap (traced: all start within 0.02 s). But
  wall time is set by the slowest call, and NIM's free tier varies from 0.8 s
  to 4.6 s per call regardless of size. In a timing test, 4 × 25 (2.9–4.6 s)
  was no faster than 2 × 50 (2.7–3.3 s). **Tail latency** dominates fan-out.
- Decision: keep **top 50, one reranker call**.

## 2026-11-24 — A 4x bigger rewriter didn't help; it was just slower

Same pipeline (F: v2 prompt + structured + year guard + rewritten and raw
question merged, then nemotron-3.5-rerank-8b), 51 dev questions. Only the
rewriter model changed.

| Rewriter | Company filter | Recall@5 | @20 | @50 | Rewrite time (median / slowest) |
|---|---|---|---|---|---|
| Nemotron 3.5 Lightning (30B, 3B active) | on | 86% | 96% | 98% | under 1 s |
| Nemotron 3.5 Lightning | **off** | **92%** | **98%** | 98% | under 1 s |
| Nemotron 3.5 Super VL (120B, 12B active) | on | 90% | 98% | 100% | 11.5 s / 32.4 s |
| Nemotron 3.5 Super VL | off | 92% | 96% | 96% | 11.5 s / 32.4 s |

- With the company filter off, the two models tie (92% top-5). Every gap
  here is 1–2 questions out of 51, which is noise.
- Super picks the company slightly better, so the filter hurts it less. But
  it gave two different rewrites of the same question at temperature 0 in a
  spot check, and it is ~15x slower on every question.
- **Conclusion:** the rewriter's slips are mostly the normal losses of
  rewriting, not a weak-model problem. Keep the small model, and keep the
  raw-question merge as the safety net.

## 2026-11-24 — A reranker lifts top-5 from ~65% to 86%

Pipeline: rewrite → hybrid search (top 50) → `nvidia/nemotron-3.5-rerank-8b`
re-sorts the 50 using the original question → check. Same 51 dev questions,
free on NIM. No Decisions API involved.

| Normal mode | Recall@5 | @20 | @50 |
|---|---|---|---|
| E, search only | 69% | 92% | 96% |
| **E + rerank** | **86%** | 94% | 94% |
| F, search only | 61% | 88% | 98% |
| **F + rerank** | **86%** | **96%** | **98%** |

- Without the company filter, rerank does even better at the top: 90% (E)
  and 92% (F) top-5. Once a strong reranker sorts the list, a wrong company
  guess costs more than the filter helps.
- Cost and speed: about 40K tokens per call (50 chunks). Median 2.1 s,
  slowest 14.7 s. NIM safety filter: 1 passage refused per run, handled by
  splitting the batch.
- Endpoint: `ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking`
  (dots, not underscores). The older NIM rerankers were retired on 2026-08-25.
- **What this means for the experiment:** this is D1, the classic reranker
  baseline, and it sets a high bar. The Decisions API (D3) now has to beat
  86% top-5, or match it more cheaply or faster, to be the headline.

## 2026-11-24 — Rewriter experiments: finance-aware prompt lifts top-5 from 55% to 69%

All on the 51 dev questions, normal mode, NVIDIA embeddings, free.

| Run | Change | Recall@5 | @20 | @50 |
|---|---|---|---|---|
| Baseline | v1 prompt, JSON parsed from text | 55% | 86% | **100%** |
| A | v1 + structured output (schema; company is an enum of the 32 names) | 53% | 86% | **100%** |
| B | v2 finance prompt + structured | 57% | 86% | 94% |
| C | B + year boost 0.005 | 55% | 92% | 94% |
| D | B + year boost 0.01 | 61% | 90% | 96% |
| E | D with v2 fixed (no invented years or doc types) | **69%** | **92%** | 96% |
| F | E + strip invented years + also search the raw question (RRF fusion) | 61% | 88% | 98% |

- **Structured output** (`response_format` json_schema, strict) works on NIM.
  It doesn't change recall, but it makes invented companies and broken JSON
  impossible: 0 unparseable rewrites in every run.
- **Finance prompt v2** (translate shorthand into filing line items, name the
  ratio's components, drop "round to 2 decimals") helps find the right page,
  mostly inside the right filing: oracle @20 went from 92% to 98%.
- **v2 overreached at first.** It added "proxy statement 2023" to a question
  with no year, and the gold filing is from 2022. The example "proxy vote
  results" in the prompt primed it. Even after the fix, the small model still
  adds the year sometimes. Prompts are requests, not guarantees.
- **Multi-query fusion** (rewrite + raw question) recovers recall@50 (98%)
  but dilutes the top 5 (69% to 61%).
- **Caution:** ±2 points is 1 question out of 51. Seven runs on the same dev
  set start to overfit it, so tuning stops here and the final call is
  checked on the test set in Step 7.

## 2026-11-24 — The rewriter guessed a company and silently broke search

- **What happened:** dev question *"Were there any board member nominees
  who had substantially more votes against joining than the other
  nominees?"* (gold: Foot Locker 8-K, 2022-05-20). The question never names
  a company. The rewriter (Nemotron Lightning) picked **"Microsoft"** from
  the company list anyway. The company filter then searched only Microsoft
  filings, so the gold page never appeared in the top 50.
- **How we caught it:** the full dev recall run. It was the only question
  where the gold page was missing from the top 50, and without the filter
  the gold page ranked #1.
- **Fix:** the rewriter prompt now says to pick a company *only if the
  question names it or an obvious nickname (JnJ); otherwise null. Never
  guess.* After the fix the rewriter returns null for this question, the
  gold page ranks #1, and normal-mode Recall@50 went from 98% to 100%.
- **Lesson:** an LLM that fills in a filter value confidently is worse
  than one that says "unknown". A wrong filter doesn't fail loudly; it hides
  the right answer. Validate extracted filters, and let "don't know" be a
  valid output.
- **Interview terms:** metadata filter extraction, silent failure, null as
  a valid output, error analysis on a dev set.

## 2026-11-24 — NVIDIA vs Gemini embeddings: a tie, so we chose free

- Same 31 dev questions, same search. Recall@5 was 52% for NVIDIA and 48%
  for Gemini, a one-question difference. Head to head, NVIDIA won on 15 and
  Gemini on 10, with 6 ties.
- Chose NVIDIA `nemotron-3.5-embed-8b`: equal quality, and free.
  Not tested: `gemini-embedding-2`.

## 2026-11-24 — NVIDIA's safety filter rejects ordinary SEC text

- NIM's free embedding endpoint returned HTTP 422 "content safety
  screening" on normal filing text (Block, CVS Health, Adobe: fraud, drugs,
  payments crime).
- Fix: split a rejected batch in half recursively to isolate the flagged
  chunk, skip it and log its id. 32 of 19,251 chunks (0.2%) were rejected,
  none of them gold pages. They stay reachable via keyword search.
- **Lesson:** hosted APIs have hidden policies. Measure what they reject
  before trusting them with your corpus.

## 2026-11-24 — PDF parsing overheated the laptop (3 hard reboots)

- pymupdf4llm's layout model (onnxruntime) uses every CPU core by default.
  "2 workers" was really about 14 cores. The laptop cut power 3 times
  (Kernel-Power 41).
- Fix: cap onnxruntime to 2 threads per worker, run at low priority, and
  make parsing resumable per filing.
- **Lesson:** check what a library does under the hood; the workers you
  set aren't always the threads you get.

## 2026-11-24 — Decisions API 404 from the Python SDK

- `google-genai` called `/v1/decisions` and got a 404. The API only exists
  on `v1beta`. Fix: `http_options={"api_version": "v1beta"}`.
