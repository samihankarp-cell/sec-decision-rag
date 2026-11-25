# Findings log

Things that broke or surprised us, what we did, and what they teach. Each
one is a ready-made interview story. Newest first.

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
