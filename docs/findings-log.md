# Findings log

Things that broke or surprised us, what we did, and what they teach. Each
one is a ready-made interview story. Newest first.

## 2026-11-26 — Writer swap on the locked test: gpt-5.4-mini 70.7% vs Nemotron 74.7%

Owner's request: the always-answer config (D1, no Decisions API) with only the
writer changed to OpenAI gpt-5.4-mini. Same retrieval, same pages, same prompt
and JSON schema, temperature 0, reasoning off (`reasoning_effort: none`, to
match Nemotron's thinking-off), same Nemotron Ultra grader. No prompt changes
for the new model. Run: `run_benchmark.py --config D1 --writer gpt-5.4-mini
--split test --grade ultra`.

| | Nemotron 3.5 Super (120B, 12B active) | gpt-5.4-mini |
|---|---|---|
| Correct | **74 (74.7%)** | 70 (70.7%) |
| Writer tokens in / out | 628K / 62K | 649K / 50K |
| Writer retries (failed Python checks) | 9 | 25 |
| Writer cost, list price | $0.125 | $0.710 |
| Cost per question, list (whole pipeline) | **$0.0034** | $0.0093 |
| Latency p50 / p95 | 43 s / 65 s | **20 s / 32 s** |
| Writer call p50 | 16.8 s | **2.3 s** |

- Billed: $0 for both (NIM free tier; OpenAI free shared-traffic daily
  allowance, ~700K of 2.5M tokens). gpt-5.4-mini priced at $0.75 / $4.50 per 1M.
- Agreement: both right on 64, only Nemotron 10, only gpt-5.4-mini 6, neither 19.
  A 4-question gap on 99 is within noise: call it a tie on accuracy.
- gpt-5.4-mini failed the quote / number / format checks almost 3× as often; the
  retry caught most of them.
- **Lesson:** the pipeline, not the model size, carries the accuracy here; a
  12B-active open writer matches a current closed small model at about a third
  of the cost, while the closed model is about 2× faster end to end.

## 2026-11-26 — Always-answer run on the locked test: 74.7%; the gate refused more right answers than wrong ones

Owner's request: the same v3 pipeline with no refusals, to compare with
FinanceBench's always-answer baselines. Config D1 (Nemotron reranker, top-5
pages, no gate, no fact check; a writer that fails its checks still returns its
text). Locked test split, same 99 questions, v3 index; $0 billed (NIM free tier),
$0.34 at list price.

| | Gated (D4) | Always answer (D1) |
|---|---|---|
| Correct | 55 (55.6%) | 74 (74.7%) |
| Wrong | 13 | 25 |
| Abstained | 31 | 0 |
| Selective accuracy | 80.9% | 74.7% |

- Of D4's 31 refusals, **18 were answered correctly by D1** and 13 wrongly. Plus
  3 wrong → right and 2 right → wrong (D1 reads only the top 5 pages).
- The gate trades +19 correct for −12 wrong. At cut-off 0.7 it is too cautious if
  the goal is overall accuracy; it fits only when a wrong answer costs ~1.5× more
  than a refusal (19 right lost per 12 wrong avoided).
- Context: FinanceBench paper (always answer), GPT-4-Turbo shared vector store
  ~19%, per-filing store ~50%, long context ~79% (Claude 2 ~76%), oracle ~85%.
  Not directly comparable (150 vs 99 questions, human vs LLM judge).
- **Lesson:** a selective system's own numbers (81% when it answers) hide what
  its refusals cost; only an always-answer run of the same pipeline shows it.
- Next, if pursued: pick the gate cut-off on dev for a stated cost ratio, then
  one disclosed test run. Not done.

## 2026-11-26 — Locked test with v3: 55.6% (was 53.5%), 80.9% when it answers; dev's +22 points did not transfer

One disclosed re-run of the 99 locked test questions (sha256 matched
data/splits/test.sha256 first), v3 pipeline (writer v2, quote fix, Nemotron
Parse, DB secrag_v3), nothing tuned on test.

| | v1 test | v3 test |
|---|---|---|
| Correct | 53 (53.5%) | 55 (55.6%) |
| Selective accuracy | 75.7% | 80.9% |
| Wrong answers | 17 | 13 |
| Abstained | 29 | 31 |
| Billed | $0.18 | $0.17 |

- Per question: 11 became correct, 9 stopped being correct (net +2). 7 of the
  17 old wrong answers now abstain instead.
- Where v3 still loses its 44 points (stage counts only, no test question read):
  13 wrong answers, 11 writer answers failing the Python checks (mostly calculator
  misuse), 10 gate refusals (best 0.17-0.70), 6 fact-check blocks, 4 "info missing".
- **Lesson:** dev said 43% → 65%; the locked test said 53.5% → 55.6%. We chose
  what to fix by reading dev failures, so even general fixes favour dev, and 51
  questions swing several points per run. The gain that held is trust: 4 in 5
  answers right instead of 3 in 4, and fewer wrong answers.

**Calculator fix (dev evidence only).** On dev the writer kept writing earlier
results straight into formulas: `(c1 + c2 + c3) / 3`, `{c1} / 17606 * 100`,
`average(c1, c2)` — rejected as unknown names or as Python sets. Fix: calculator
formulas may name earlier results (`c1` or `{c1}`), `average()` is allowed, and
any other number in a formula must equal a checked input or be a standard
constant (100, 1000, 365, 360, 12, 4, 3, 2, 1, 0), closing a loophole where a
typed number skipped the quote check. Offline replay of saved dev replies: 3
blocked answers now pass (Corning, Activision right; MGM 9.1% wrong, a nested
average). Live dev run (v4): 33/51 again, selective 76.7%. MGM and Boeing
segments became correct; Pfizer and Foot Locker flipped to abstain for unrelated
reasons; Adobe and AmEx now answer wrongly (definition / "not applicable").
- The run exposed a bug in the rounding fix: "Round your answer to two decimal
  places" was not recognised, so Corning's right DPO came out 63.9 (gold 63.86).
  Fixed: up to three words may sit between "round" and "to".
- **Decision:** stop iterating against dev here; run-to-run noise (±several
  questions on 51) is now larger than the effect of single fixes.

## 2026-11-26 — v2 writer, Nemotron Parse (v3): dev 43% → 65%; the parser alone is +3 and within noise

All on the 51 dev questions, D4, graded by Nemotron 3 Ultra. Nothing tuned to
test questions; every fix is general and has offline tests (84 passing).

**1. Error analysis of the v1 dev failures (29).** Traced each one to its cause:
13 calculation chaining (the writer could not feed c1's result into c2, e.g.
average inventory → turnover), 5 "none / not applicable" answers treated as
failures, 4 wrong or incomplete facts, 2 right numbers with a wrong
conclusion, 5 one-offs. My guess beforehand blamed the gate; it was 1-4 of 29.

**2. Writer v2 (owner approved fixes 1-5; "missing line item = 0" rejected).**
- Chaining: an input may cite an earlier calculation ("page": "c1"); Python
  inserts the exact result. Only earlier ids; facts can't do it.
- Number rule (owner's wording): an answer built on numbers must state at
  least one of them; a text answer needs none. Was: every listed fact.
- Brackets are negative ("(1,749)" → -1749), except cash paid out.
- No doubled units ("5.11%%"); the question's "round to N decimals" is obeyed.
- "None / did not happen" is an answer, not a refusal.
- Result: 25/51 (49.0%), answered 35, selective 71.4% (v1: 22, 28, 78.6%).

**3. Quote check accepts "..." gaps and copied JSON escapes** (J&J lost a
right answer to `... $10.15 ... $9.80` and `</sup>`). Pieces must
still be on the page, in order, within 300 characters.

**4. Parser swap: pymupdf4llm → NVIDIA Nemotron 3.5 Parse** (page image →
text, `src/secrag/nemoparse.py`, `scripts/parse_nemotron.py`, output in
data/parsed_nemo, DB `secrag_v3`; old parse and DB untouched).
- Why: the old parser printed every table cell on its own line on the main
  statements (Boeing, AES, Adobe, 3M...), so labels sat lines away from numbers.
- Pilot (20 dev gold pages): same 1,322 numbers, 0 misread table numbers.
  One chart was mislabelled (J&J U.S. sales given as Europe), so charts are dropped.
- Full run: 12,013 pages, 2 h 39 min, 12.3M output tokens, free tier (no list price published).
- Silent failures with finish_reason "stop": a skipped block (Amcor 2020 balance
  sheet lost its whole equity section) and one gibberish page. Fix: a page must
  keep ≥98% of the PDF text layer's numbers and ≥50% of its length, else it keeps
  the old text. The model is deterministic: all 739 failing pages failed their retry.
- Final: 11,274 pages (93.8%) new; numbers on a labelled line 70% → 94%;
  numbers kept on new pages 99.92%.
- Search on the new index ties the old (top-5 92% vs 94%: one question at rank 5 → 6).

**5. Dev results and the ablation that separates the parser**

| Run | Change | Correct | Answered | Selective |
|---|---|---|---|---|
| v1 | – | 22 (43.1%) | 28 | 78.6% |
| v2 | writer fixes | 25 (49.0%) | 35 | 71.4% |
| ablation | + quote fix, old parser | 30 (58.8%) | 41 | 73.2% |
| v3 | + quote fix, new parser | 33 (64.7%) | 42 | 78.6% |

- Parser alone (ablation → v3): +6 / -3 questions, net +3, selective 73% → 79%.
- But v2 → ablation flipped 9 questions with almost nothing relevant changed
  (only J&J is clearly the quote fix), so run-to-run variance on 51 questions is
  about the size of the parser's effect. The parser's +3 is suggestive, not proven.
- Remaining v3 wrong answers include 3M quick ratio "Yes, healthy" at 0.85 (the
  fact check caught it in one earlier run, not this one) and Corning 10.6% vs 10.3%.
- Billed this round: ~$0.40 for four dev runs; parsing, embedding and grading on free tiers.
- **Lesson:** change one thing at a time, and run an ablation before crediting a
  change. Here the bundle helped (+11 questions), but a single 51-question run
  can't tell a 3-question effect from luck.

## 2026-11-25 — Test run, our agent only (D4): 53.5% accuracy, 75.7% when it answers

The owner chose to report our agent alone (no rival configs). One run over the
99 locked test questions (sha256 checked first), settings as built, nothing tuned.
Graded by Nemotron 3 Ultra (93% agreement with the owner's labels, kappa 0.865).
- Answered 70, abstained 29 (29.3%), wrong 17.
- Accuracy 53/99 = **53.5%** (95% bootstrap CI 44.4-63.6%).
- Selective accuracy 53/70 = **75.7%** (CI 65.3-85.5%).
- Cost $0.0056 per question at list price ($0.55 total); $0.18 billed (Decisions).
- Latency p50 31.5s, p95 56.9s (2 workers).
- **Lesson:** the gate trades coverage for trust; about 3 in 4 answers it gives are right.

## 2026-11-25 — Step 6: D0–D4 dev ablation (D3 reaches 87.5% selective accuracy; D2 cancelled by owner)

Refactored `src/secrag/agent.py` and added `src/secrag/deciders.py` so all decider configs share the exact same retrieval pool and writer (49/49 offline tests passing). Ran D0, D1, D3, and D4 across all 51 dev questions (graded by Nemotron 3 Ultra):
- **D0** (no rerank, no gate): 51/51 answered, **54.9%** accuracy, \$0.00150/q list, \$0.0000 billed.
- **D1** (Nemotron reranker, no gate): 51/51 answered, **51.0%** accuracy, \$0.00375/q list, \$0.0000 billed.
- **D3** (Decisions rank + gate + fact check): 24/51 answered (52.9% abstain), **41.2%** accuracy, **87.5%** selective accuracy, \$0.00826/q list, \$0.3310 billed.
- **D4** (Nemotron reranker + Decisions gate + fact check): 28/51 answered (45.1% abstain), **43.1%** accuracy, **78.6%** selective accuracy, \$0.00583/q list, \$0.0979 billed.
- **D2** (`gemini-3.8-flash` judge): `gemini-2.5-flash` returned 404 for new users; switched to `gemini-3.8-flash` (\$0.75/\$3.75 per 1M), then cancelled by the owner after 2/51 dev questions (~\$0.074 billed) to focus on Decisions vs. ungated baselines.
- **Tuning & freeze:** Swept `fact_threshold` on D4 dev traces (`0.3`–`0.7`); `0.5` maximizes valid passes (28/31 vs 27 at 0.6/0.7 and 25 at 0.4). Froze all thresholds in `config/frozen.yaml`.
- **Lesson:** Gating trades overall coverage (~45–53% abstention) for dramatic precision on answered questions: **87.5% selective accuracy** (D3) and **78.6%** (D4) vs **51–55%** when ungated (D0/D1).

## 2026-11-25 — Step 5: D4 dev baseline (43.1% acc, 78.6% selective) and grader picked (Nemotron 3 Ultra, κ = 0.865)

Built the resumable benchmark runner (`scripts/run_benchmark.py`), the LLM-as-judge grader (`src/secrag/grader.py`), and the 30-answer hand-labeling page (`scripts/label_server.py`, `scripts/label_page.html`), with 6 new offline tests (44/44 passing).
- **D4 over all 51 dev questions:** 28 answered, 23 abstained (45.1% abstain rate); list-price cost \$0.00583/q (\$0.2973 total), **\$0.0979 billed** (Decisions only); latency p50 44.44s, p95 76.58s.
- **Grader showdown (30 hand-labeled items):**
  - **Nemotron 3 Ultra (`nvidia/nemotron-3-ultra-550b-a55b`):** **93.3% agreement (28/30), Cohen's κ = 0.865**; dev accuracy **22/51 (43.1%)**, selective accuracy **22/28 (78.6%)**; grader list cost \$0.0092.
  - **Kimi K3.1 Pro (`moonshotai/kimi-k3.1-pro`):** 86.7% agreement (26/30), Cohen's κ = 0.727; dev accuracy 20/51 (39.2%), selective accuracy 20/28 (71.4%); grader list cost \$0.0708.
- **Decision:** Nemotron 3 Ultra wins on both human agreement and list price (~7.7x cheaper).
- **Lesson:** Hand-checking 30 items turned "pick a judge" into a measured decision (κ = 0.865 vs 0.727) and confirmed selective accuracy (78.6% on answered questions) is strong even though a 45.1% abstain rate pulls overall accuracy down to 43.1%.

## 2026-11-25 — Second run (8 dev questions): 4 answered, 4 abstained, none from chunking

Super writer, fixed checks. 4 of 8 were answered, and by eye all 4 match the
gold (not graded yet). Billed $0.0135; at list price the pipeline was about
$0.005 per question. Each abstain was traced to its cause, and the answer
pages were all clean single chunks:
- **Verizon, my check:** "$308 billion" was recorded as 308,000 USD millions
  and rejected. Fixed: the value check understands thousand / million /
  billion scales. Then a second strict rule fired: calculation inputs the
  writer also listed under "facts" had to appear in the answer. Fixed: only
  true lookups must. A writer replay now passes: "Yes… capex $23,087 million
  = 16.87% of revenue…".
- **3M quick ratio, my retry design:** the right page was rank 1 with page
  score 0.94, but "enough" peaked at 0.69 (cut-off 0.7). The query retry then
  started with no pages, and the fallback used only the retry's pages, so the
  best page was lost. Fixed: pages kept in pass 1 are carried into the retry
  and the fallback.
- **Ulta acquisitions, retrieval:** the evidence for "none" is a dash on the
  cash flow statement, which never made the top 50. An absence question;
  Step 6.
- **Boeing gross margin, writer judgment:** right page at rank 2, gate 0.72.
  The parser lost the label on the gross-profit row, and the writer said
  gross margin isn't reported. Left as is (no tuning to one question).
- **3M re-run after the carry fix:** the balance sheet (0.94) stayed in every
  retry round, and "enough" reached 0.72 in retry round 4, so it got to the
  writer. The writer then listed every input (cash $4,258M, marketable
  securities $56M, receivables $4,947M, current liabilities $10,936M) but
  refused: the tool says "short-term investments" and the page says
  "marketable securities". That's the same over-literal matching as Boeing
  ("cost of sales" vs "cost of goods sold"). A general fix ("match tool
  inputs by meaning") is a prompt change, so it waits for the user's OK.
  Billed $0.008 (8 gate rounds, up to 16 pages each).
- **Rule added (user's OK, 2026-11-25):** "A tool's inputs may appear in a
  filing under a different but equivalent name; match them by meaning, not
  by exact wording." It names no company or question. A new test fails if
  any FinanceBench company name appears in the prompt or the tool list.
  Free writer replay:
  - Boeing: no change; it still says cost of goods sold isn't given.
  - 3M: now computes the quick ratio from the right four lines, (4,258 + 56
    + 4,947) / 10,936 = 0.85, using the CFA definition. But it concludes
    "Yes, reasonably healthy… more than enough to cover current
    liabilities", which contradicts its own 0.85. A wrong conclusion is
    worse than an abstain. The replay skips the fact check, so whether
    Decisions' contradiction check catches it is untested.
  - **Full re-run of 3M:** the Decisions fact check caught it. The
    contradiction score was 0.71, and after the rewrite 0.84, so it abstained.
    The claims and numbers all scored 0.89–0.99; only the conclusion was
    wrong. Two problems remain:
    - The feedback ("the passages may contradict the answer") is too vague.
      The rewrite got worse: "0.85x… exceeds 1.0x".
    - The abstain message repeats the rejected sentence ("What I found: Yes…
      exceeds 1.0x"), so a user still reads the wrong claim.
    **Fixed (user's OK):** the abstain message now lists only figures that
    passed the Python checks and weren't doubted by the fact check, plus
    results computed from them. It never repeats the rejected sentence. On
    the 3M trace: "Checked figures: cash 4,258 USD millions (P1); short term
    investments 56…; receivables 4,947…; current liabilities 10,936…; quick
    ratio = 0.85."
    The gate's "enough" also moved between identical runs (first pass
    0.56–0.69 before, 0.60–0.65 now). Decisions isn't fully deterministic.
    Billed $0.0084.
  - Note: the gold 0.96 is (current assets - inventories) / current
    liabilities, a common variant. Our library keeps the CFA definition. We
    don't switch definitions to match the benchmark.
- **Lesson:** "abstain" bundles very different causes. A trace per node is
  what turns "4 failures" into 2 code bugs, 1 retrieval gap and 1 model
  judgment.

## 2026-11-24 — First agent trial: the writer swap, and placeholder bugs

First real run of the Step 4 agent on dev questions (stopped after 5 of 8).
Two writers saw identical pages (search, gate and fallback cached).
- **Mistral Large 4 dropped (user's call):** 2–12 minutes per answer on NIM.
  4 of 4 replies could not be parsed as JSON, so it gave zero usable answers.
  It was also ~15x Super's list price.
- **Nemotron Super:** under a minute per answer, ~$0.001–0.003 per answer at
  list price. But only 1 answer of 5 was really usable, and the main causes
  were my prompt and code, not the model:
  - "{result}" was meant for computed values. On plain lookups it wrote
    `{result}` or `{number_name}` instead of the number.
  - The fact check passed an answer with an unfilled placeholder.
  - Only one tool call fits per answer, so "did the margin improve?" (two
    margins, then compare) doesn't fit.
  - A formula used `revenue` when the number was named `revenue_2022`.
  - Answers were too terse ("0.1 percentage points" instead of "Yes, it rose
    from 20% to 20.1%").
- **Gate:** an "absence" question ("what acquisitions did Ulta make?",
  answer: none) never reached "enough". You can't easily prove something
  isn't there.
- **Lesson:** run the real thing early. Five questions surfaced more design
  bugs than 21 offline tests, because the tests checked the code I meant to
  write, not how a model reads the prompt.

**Fixes (2026-11-25), each with a failing test first:**
- **Structured tool inputs (user's design):** each tool input now holds the
  number itself (value, unit, page, quote). There are no names left to
  mismatch.
- **Several calculations per answer** (c1, c2, ...), so comparisons fit.
- **Lookups write the number directly.** Python now fails any `{...}` left in
  an answer, and any looked-up number missing from the answer.
- **Yes/no questions must start with Yes or No.** The prompt asks for the
  conclusion plus the numbers behind it.
- **Calculator results carry a declared unit** (e.g. "percentage points").
- **Quote check bug:** parsed pages are Markdown tables (`|`, `**`, `<br>`),
  and a true quote was rejected. It now ignores the markup and lets a row
  label sit a few cells before its number.
- **Both writer tries are saved in the trace**, with the raw reply.
- **Replay (NIM only, same pages):** the placeholder, quote and terse-answer
  bugs no longer appear. One question is still answered "metric not useful"
  when the inputs are on the page; left as is, because nudging the prompt
  for one question would be tuning to the benchmark.
- **Mistake caught:** while fixing, I had put dev-question answers into the
  prompt as examples, and added a synonym because of one question. Both
  were removed. Prompt examples now use made-up numbers.

## 2026-11-24 — Where the gold pages scored: a "pass at 0.7" rule would strand 7 of 49 questions

Counted offline from `data/results/ranker_showdown_dev.jsonl`. These are the
Decisions per-page probabilities from the ranking showdown: 75 gold pages
and 2,475 other pages across 49 dev questions. No new API calls.

| Score | Gold pages | Other pages |
|---|---|---|
| 0.9+ | 40 | 19 |
| 0.7–0.9 | 18 | 75 |
| 0.5–0.7 | 9 | 103 |
| 0.3–0.5 | 5 | 239 |
| 0.1–0.3 | 3 | 724 |
| under 0.1 | 0 | 1,315 |

- 17 of 75 gold pages (23%) scored under 0.7. If only pages at 0.7+ were
  kept, 7 of 49 questions would lose every gold page.
- The lowest gold score was 0.21. Dropping pages under 0.2 loses none and
  still throws out about 3 in 4 of the other pages.
- **Lesson:** a probability can be a reliable "no" and an unreliable "yes"
  at the same time. Use it to throw out pages you're sure about, not to
  pick winners.
- Caveat: scored as one call over 50 pages; the widening-rounds gate
  judges 5 at a time, so it is re-checked in the Step 4 traces.

## 2026-11-25 — Five outside rewriter suggestions: none beat the current rewriter

Sandbox on the rewrite step only. Everything else was the locked pipeline
(search rewrite + original, RRF, no company filter, top 50,
nemotron-3.5-rerank-8b), 51 dev questions, free. Each variant changed one
rule of v2 (`src/secrag/rewrite_variants.py`). Scores only; no question
text was read.

| Variant | Change | Top5 | Top20 | Top50 | Gold lands: 1-5 / 6-20 / missing |
|---|---|---|---|---|---|
| **v2 (current, re-run)** | – | **94%** | **98%** | **98%** | 48 / 2 / 1 |
| s1 | nickname → nickname + full company name | 92% | 96% | 96% | 47 / 2 / 2 |
| s2 | shorthand + co-occurring anchor terms | 92% | 96% | 96% | 47 / 2 / 2 |
| s3 | retry-style: name statement/section + synonyms (tested as first pass) | 94% | 96% | 96% | 48 / 1 / 2 |
| s4 | strip question words / filler | **94%** | **98%** | **98%** | 48 / 2 / 1 |
| s124 | s1 + s2 + s4 | 92% | 96% | 96% | 47 / 2 / 2 |

- Every gap is 1 question (2 points), which is noise. **Keep v2.**
- Adding words (s1, s2, s124) slightly diluted search: the classic
  query-expansion con.
- s4 ties v2. The current prompt already drops most filler.
- s3 is still the right shape for a *second* pass (it names sections), but
  it doesn't help as a first pass.
- **Where the gap is:** 48/51 gold pages land in the top 5. Only 2 sit at
  ranks 6–20 (a ranking/gate problem) and 1 is never found (a search
  problem). There's essentially nothing left for the rewriter to fix; the
  remaining wins belong to the gate's widening and retry loop.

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
