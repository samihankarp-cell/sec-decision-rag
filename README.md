# Decision-Gated RAG over SEC Filings

An agent that answers financial questions from 10-K / 10-Q / 8-K filings,
grounds every number in a quoted source page, does all maths in a sandboxed
calculator, and **abstains when its evidence is thin**. Benchmarked on
[FinanceBench](https://arxiv.org/abs/2311.11944) with a hash-locked test split.

The point of the project is the evaluation, not a leaderboard number: every
change was measured on a dev split, checked with ablations, and reported on a
locked test split that was run only when a version was finished.

## Headline results (locked test split, 99 questions)

Two operating points of the same v3 pipeline:

| Mode | Correct (overall) | Right when it answers | Wrong answers | Abstained | Cost / question* |
|---|---|---|---|---|---|
| **Always answer** (no gate, no fact check) | **74 (74.7%)** | 74.7% | 25 | 0 | $0.0034 |
| **Gated** (abstains when unsure) | 55 (55.6%) | **80.9%** | **13** | 31 | $0.0054 |
| Gated, v1 (before this round of fixes) | 53 (53.5%) | 75.7% | 17 | 29 | $0.0056 |

\* list price of every model call, including the ones run on free tiers.
Median latency 36–43 s per question. Graded by an LLM judge (Nemotron 3 Ultra)
that agrees with hand labels on 93% of 30 items (Cohen's κ = 0.87).
"Abstained" counts as not correct in the overall column.

**The trade-off:** abstaining removes 12 wrong answers but also 19 right ones.
Of the gated run's 31 refusals, 18 would have been answered correctly, so the
gate (cut-off 0.7, chosen on dev) is too cautious for an overall-accuracy goal;
it is the right setting only when a wrong answer costs much more than a refusal.

**What v3 bought over v1 (gated):** about 4 in 5 answers are now right (was 3 in
4) and wrong answers fell by 24%.

## Pipeline

```
ONE-TIME SETUP
  PDF filings ──► page parser ──► chunks ──► embeddings + keyword index (Postgres + pgvector)
                  Nemotron 3.5 Parse (vision), checked against the PDF text layer

EVERY QUESTION
  rewrite ─► hybrid search (rewrite + raw question, fused) ─► 8B reranker
     ─► sufficiency gate (widen in rounds of 5; retry the query; page-image fallback)
     ─► writer (quotes every number, calls tools) ─► Python checks ─► fact check
     ─► answer, or "not confident enough" with only checked figures
```

- **Retrieval:** query rewriter (Nemotron 3.5 Lightning), NVIDIA `nemotron-3.5-embed-8b`
  embeddings, keyword search, reciprocal-rank fusion, `nemotron-3.5-rerank-8b`.
  The right page is in the top 5 for 92–94% of dev questions. No company filter:
  an LLM-guessed filter hid the answer and lowered top-5 from 92% to 86%.
- **Sufficiency gate:** a calibrated decision model scores "do these passages
  contain enough to answer?" (AUROC 0.94 on dev); cut-off 0.7, frozen on dev.
- **Writer:** Nemotron 3.5 Super. Every number carries its page and a verbatim
  quote. Arithmetic goes to a formula library or a sandboxed calculator
  (Python `ast`, no `eval`); calculations can chain (`average` → `turnover`), and
  any number typed into a formula must be a checked input or a standard constant.
- **Python checks (free, exact):** quote is on the page, value is in the quote,
  placeholders filled, yes/no questions start with Yes or No, a numeric answer
  states at least one of its numbers.
- **Fact check:** one decision-model call over the cited pages scores each claim,
  each number and "does anything contradict the answer?".

## What changed from v1 to v3 (and what each change was worth)

All measured on the 51 dev questions; the test split was not used for any of it.

| Run | Change | Correct | Selective |
|---|---|---|---|
| v1 | – | 22 (43.1%) | 78.6% |
| v2 | writer fixes from error analysis | 25 (49.0%) | 71.4% |
| ablation | + quote-check fix, **old** parser | 30 (58.8%) | 73.2% |
| v3 | + quote-check fix, **new** parser | 33 (64.7%) | 78.6% |
| v4 | + calculator naming, rounding fix | 33 (64.7%) | 76.7% |

1. **Error analysis first.** The 29 v1 dev failures traced to: calculation
   chaining 13, "none / not applicable" answers 5, wrong facts 4, wrong conclusion
   from right numbers 2, one-offs 5. (The gate, my first suspect, was 1–4.)
2. **Writer v2:** chained calculations, a number rule by answer type, negative
   numbers in brackets, no doubled units, rounding as the question asks, "none"
   counts as an answer.
3. **Vision parser.** pymupdf4llm printed every table cell on its own line on the
   main financial statements. Nemotron 3.5 Parse keeps rows: numbers sharing a
   line with their label went from 70% to 94% across 12,013 pages, with 99.9% of
   numbers preserved. It also skipped whole blocks silently (one balance sheet lost
   its equity section) and once produced gibberish, so each page must keep ≥98% of
   the PDF text layer's numbers or it keeps the old text (6% of pages).
4. **The ablation:** the parser alone was worth about +3 dev questions, which is
   within run-to-run noise (9 questions flipped between two runs with almost
   nothing relevant changed). It is reported as suggestive, not proven.

**Dev vs test.** Dev said 43% → 65%; the locked test said 53.5% → 55.6%. Fixes
were chosen by reading dev failures, so they favour dev even when general, and
51 questions swing by several per run. The locked test is the number to trust.

## Where this sits among published FinanceBench results

These numbers are **not directly comparable**: different question subsets (the
paper's public set is 150 questions, ours is a 99-question split), different
graders (human vs LLM judge), and different treatment of refusals.

| System (source) | Setting | Correct |
|---|---|---|
| GPT-4-Turbo, closed book (FinanceBench paper, 2023) | no retrieval | 9% |
| GPT-4-Turbo, shared vector store (paper) | RAG over all filings, like ours | ~19% |
| GPT-4-Turbo, one vector store per filing (paper) | told which filing to search | ~50% |
| **This project, gated** | **RAG over all filings, abstains when unsure** | **55.6% (80.9% when it answers)** |
| **This project, always answer** | **RAG over all filings, small open models** | **74.7%** |
| Claude 2 / GPT-4-Turbo, long context (paper) | whole filing in the prompt | ~76% / ~79% |
| GPT-4-Turbo, oracle (paper) | given the right pages | ~85% |
| Recent agentic systems, 2025–26 (self-reported) | frontier models, various setups | ~70–89% |

Read it as: in the paper's always-answer setting, this pipeline lands about level
with GPT-4-Turbo and Claude 2 reading the whole filing, and roughly 4× the paper's
realistic shared-store RAG baseline, while searching all 84 filings at once. It
stays below frontier-model agents. The writer is a 120B-parameter open model (12B
active) at a third to half a cent per question.

## Lessons (full log: [docs/findings-log.md](docs/findings-log.md))

- **Run an ablation before crediting a change.** A bundle of fixes added 11 dev
  questions; the headline component (the parser) explained about 3 of them.
- **Keep a locked test set.** Dev improvements shrank from +22 points to +2.
- **Verify model output against something exact.** The vision parser reported
  "finished" on pages it had silently truncated; the PDF text layer caught it.
- **LLM-filled filters fail silently.** A guessed company filter hid the right page.
- **Abstention trades coverage for trust, and the trade must be measured.** The
  gate looked good on its own numbers (81% when it answers) but refused more right
  answers (18) than wrong ones (13); an always-answer run was needed to see that.

## Running it

Requires Python 3.12+, Docker (Postgres + pgvector), NVIDIA NIM API keys and a
Gemini API key (decision model) in `.env` (see `.env.example`).

```bash
docker compose up -d                                   # Postgres + pgvector
python scripts/parse_nemotron.py                       # pages -> data/parsed_nemo
SECRAG_PARSED_DIR=parsed_nemo python scripts/ingest.py load
SECRAG_PARSED_DIR=parsed_nemo python scripts/ingest.py embed nim
python scripts/ingest.py index
python scripts/run_benchmark.py --config D4 --split dev --grade ultra
python -m pytest tests -q                              # offline tests, no API calls
```

`SECRAG_PARSED_DIR` picks the parse (`parsed` = the original pymupdf4llm text,
`parsed_nemo` = Nemotron Parse); `DATABASE_URL` picks the index.
