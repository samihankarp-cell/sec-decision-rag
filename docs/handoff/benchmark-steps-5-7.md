# Handoff: build the benchmark (Steps 5–7) for Decision-Gated RAG over SEC filings

You are a coding agent taking over a working project. The agent (the product) is
built and committed. Your job is the **benchmark**: a trustworthy grader, four
rival "deciders", and one honest test run with charts. Read this whole brief
before touching anything.

## Who you work for

The owner is building this as a portfolio piece for AI-engineer interviews. He is
**not technical** and is here to learn. So:
- Before each step (5, 6, 7), give him a short plan in plain words: what you'll
  build, why, and how you'll know it worked. Wait for his OK. Inside a step, work
  without stopping, except at the stop points listed below.
- For everything you build, give the plain idea plus the proper term (e.g.
  "a second model marks the answers: LLM-as-judge").
- After each step, show him the result: a number, a table or a chart.

## The project in one paragraph

Repo: `C:\Users\samih\projects\sec-decision-rag` (git, branch `master`, Python
3.12 with `uv`; run things with `uv run ...`). It answers questions about SEC
filings (FinanceBench open sample: 150 questions, 84 filings). Retrieval finds
pages; **"deciders"** sit at the decision points (rank the pages, decide if the
evidence is enough, check the answer). The experiment runs the *same* agent with
different deciders and compares accuracy, cost, speed and calibration. The
headline question: can a decision-only model (Gemini Decisions API,
`gemini-decision-1`) replace LLM calls inside an agent, and at what cost?

Read first, in order:
1. `docs/superpowers/plans/2026-11-24-build-plan.md` (the plan; Steps 5–7 are yours)
2. `docs/superpowers/specs/2026-11-19-decision-gated-rag-design.md` (sections 5.3–5.5:
   deciders, protocol, metrics)
3. `docs/findings-log.md` (what broke and what we learned; newest first)

## Hard rules (breaking any of these ruins the benchmark)

1. **The test split is locked.** `data/splits/test.jsonl` (99 questions) is used
   **once per config, in Step 7 only**. Before that run, check the file against
   `data/splits/test.sha256`. Never read test questions, answers or evidence
   before Step 7, and never change anything after seeing test results. All
   building and tuning happens on `data/splits/dev.jsonl` (51 questions).
2. **No tuning to the benchmark.** Never change a prompt, example, synonym or
   setting because of a specific FinanceBench question or answer. Never put a
   benchmark company, figure or answer into a prompt; examples use invented
   names and numbers. A test (`test_prompt_names_no_benchmark_company`) guards
   the writer prompt; add the same guard for any prompt you write. Fixing a real
   **code** bug found on dev is fine. Any **tuning** on dev (thresholds, cut-offs)
   needs the owner's OK first: bring him the numbers and a recommendation.
3. **Count every token at list price.** Every model call is priced in the trace,
   including NVIDIA NIM calls that are free to us. Prices live in
   `src/secrag/prices.py` with a source URL each; `prices.cost()` raises on an
   unknown model (never a silent $0). Add any new model there, with a source.
4. **Budget: $5 billed in total for Steps 5–7.** "Billed" means real charges
   (today only Decisions; Gemini Flash once you add D2). Keep a running ledger in
   `data/results/spend_ledger.jsonl` (one line per run: date, what, billed $,
   list-price $). **Stop and ask before any run that would push the total past
   $5.** Estimate a run's cost before starting it.
5. **The laptop overheats under load.** At most 2–3 parallel workers, and no
   all-core jobs. It has hard-rebooted before. Ask before any run longer than
   about 30 minutes.
6. **Grader independence.** The grader is never Gemini (D2 and D3 use Gemini) and
   never the writer model (`nvidia/nemotron-3.5-super-vl-120b-a12b`).
7. **Don't use Mistral.** The owner dropped it (slow on NIM, unparseable replies).
8. **Don't touch someone else's experiment.** These uncommitted files belong to
   another agent's rewriter sandbox: `src/secrag/rewrite_variants.py`, the change
   in `scripts/eval_retrieval.py`, the 3-line `prompt.startswith("s")` branch in
   `src/secrag/retrieve.py`, and the findings-log entry "Five outside rewriter
   suggestions". Leave them as they are and don't commit them.
9. **Git:** commit only with the owner's OK, one commit per step, matching the
   existing message style (`git log`). **No `Co-Authored-By` trailer** (the
   owner's rule). Never commit `.env` or `data/` (both are git-ignored).

## What already exists (don't rebuild it)

| File | What it does |
|---|---|
| `src/secrag/retrieve.py` | `Retriever(db.connect())`, `run_retrieval(retriever, question)`: rewrite (Nemotron Lightning), hybrid pgvector + full-text search on rewrite + raw question, RRF, top 50, Nemotron rerank. Locked: Recall@5 92%, @20 98% on dev. |
| `src/secrag/decisions.py` | Decisions API client (`api_version="v1beta"` is required). `ask(payload, {key: question})` returns probabilities; `rank_with_decisions()`; `check_sufficiency()`. |
| `src/secrag/gate.py` | Widening-rounds gate: rounds of 5 pages up to rank 20; per-page "useful?" + set-level "enough?"; drop under 0.2; "enough" at 0.7; `writer_pages()` sorts best first, cap 10. Takes an injectable `ask`. |
| `src/secrag/writer.py` | Writer (Nemotron Super): structured JSON with facts, calculations (tool inputs hold the numbers) and claims; Python checks (labels, quotes, scales, placeholders, yes/no); one retry; `abstain_message()`. |
| `src/secrag/formulas.py` | ~28 standard finance formulas (CFA definitions) and a safe `ast` calculator. |
| `src/secrag/factcheck.py` | One Decisions call per answer (claims, numbers, contradiction), `FACT_THRESHOLD = 0.5` (**provisional, tune in Step 6**); whole-page fallback with page images. |
| `src/secrag/agent.py` | LangGraph graph: retrieve → gate → (retry query → fallback) → write → fact check → answer/abstain. `build_graph(retriever, writer_model, cache)`, `ask(graph, question)` returns state with `trace`, `total_cost`. Shared `cache` lets several runs see identical pages. |
| `src/secrag/nim.py` | NIM client: 2 API keys × ~38 requests/min, shared rate limiter, retries. Reuse it for every NIM call. |
| `scripts/run_agent.py` | Runs dev questions (`--n`, `--seed`, `--ids`) and saves traces to `data/results/traces_dev/<writer>/`. |
| `tests/test_step4_offline.py` | 38 offline tests (no API calls). Keep them passing; `uv run pytest -q`. |

The current agent **is config D4** (reranker orders, Decisions gates). Database:
Postgres + pgvector in Docker (`docker compose up -d`; `DATABASE_URL` in `.env`).
Keys in `.env`: `GEMINI_API_KEY`, `NVIDIA_API_KEY_1`, `NVIDIA_API_KEY_2`.

Known open issues (don't hide them; report them):
- "Absence" questions (the true answer is "none") never pass the gate.
  Propose a general design fix to the owner in Step 6; don't build it without his OK.
- Decisions scores move a little between identical runs, so report run-to-run noise.

## Step 5: harness and grader

**Build**
1. `scripts/run_benchmark.py`: runs one config over a split.
   - 2–3 workers, the shared NIM rate limiter, resumable (skip ids already
     saved; a crash must not restart the run).
   - One trace JSON per question under `data/results/runs/<config>/<split>/`.
   - A summary table at the end.
2. `src/secrag/grader.py`: marks each answer `correct`, `incorrect` or
   `abstained`, comparing it to the gold answer.
   - Allow rounding and units ($1,616M vs $1,615.9M vs $1.6B).
   - A Yes/No answer is correct only if its conclusion matches the gold.
   - Two candidate graders on NIM: Nemotron 3 Ultra and Kimi K3.1 Pro. Check the
     exact model ids on NIM first, and add their prices with sources.
   - The grader prompt follows rule 2: no benchmark examples.
3. A small local page `scripts/label_page.html` (or a tiny local server) that
   shows 30 answers: question, gold answer, agent answer. The owner clicks
   correct / incorrect. Save his labels to `data/results/human_labels.jsonl`.
   - Sample the 30 with a fixed seed, across answered and abstained items.

**Run**
- D4 over all 51 dev questions (estimate first; expect about $0.30–0.50 billed).
- Both graders over those answers.

**STOP:** the owner labels the 30 answers. Pick the grader with the higher
agreement with him (report agreement % and Cohen's kappa).

**Done when:** a dev results table (accuracy, abstain rate, selective accuracy,
cost per question at list price, p50/p95 latency) plus the grader agreement
numbers, shown to the owner.

## Step 6: the other deciders

Make the decision points swappable with one config object per decider. The
retrieval candidates (the same reranked or unranked top 50) and the writer are
identical across configs, so only the deciders differ.

| Config | Ranking | "Enough?" gate | Fact check |
|---|---|---|---|
| D0 | search order, no rerank | none: top 5 go straight to the writer | none |
| D1 | Nemotron reranker (`nvidia/nemotron-3.5-rerank-8b`), owner's choice | none: top 5 | none |
| D2 | Gemini Flash as a yes/no judge (parse its replies; handle bad ones) | Gemini Flash, same round logic as D4 | Gemini Flash |
| D3 | Decisions (`rank_with_decisions`) | Decisions (as D4) | Decisions |
| D4 | Nemotron reranker | Decisions widening rounds | Decisions |

- Use the current Gemini Flash model and add its price with a source. D2 must
  output probabilities or a yes/no that can be scored (ask it for a 0–100
  confidence) so calibration can be compared.
- Ungated configs (D0, D1) never abstain.
- **Tuning on dev, with the owner's OK:** the fact-check cut-off, and D2's
  cut-offs. Use a small grid, then freeze everything in writing in
  `config/frozen.yaml` with the date and the dev numbers that justified it.
- **STOP:** show the frozen config and the dev table for all 5 configs, and get
  the owner's OK before Step 7.

## Step 7: the real test run and the charts

1. Check `data/splits/test.sha256`. Estimate the total cost (5 configs × 99
   questions); stop if it would break the $5 budget.
2. **STOP:** get the owner's OK to start.
3. Run each config **once** on the 99 test questions, then grade with the chosen
   grader.
4. Statistics:
   - 1,000-resample bootstrap 95% confidence intervals for accuracy and
     selective accuracy.
   - Calibration as ECE over 10 bins, plus a reliability diagram, for the
     Decisions and Gemini Flash gate probabilities against answer correctness.
5. Charts (matplotlib, PNG, in `docs/results/`):
   - cost per question vs accuracy, one point per config, with error bars
   - latency per node
   - reliability diagram
   - coverage vs accuracy for gated configs (sweep the abstain cut-off)
6. Failure gallery: 3–5 annotated failures across configs.
7. `docs/results/README.md`: the tables, the charts and an honest one-paragraph
   finding. A result where Decisions loses is still a valid finding.

**Done when:** the owner can read the results page and explain the headline
chart out loud.

## Reporting back

After each step, add a dated entry to `docs/findings-log.md` (newest first):
what was built, the numbers, anything surprising, and the lesson in one line.
Also update the spend ledger. Report honestly: if something failed or was
skipped, say so with the output.
