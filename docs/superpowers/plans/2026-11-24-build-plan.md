# Build Plan: Decision-Gated RAG over SEC Filings

Date: 2026-11-24
Status: approved 2026-11-24 (budget and cut order still open)
Design doc: `../specs/2026-11-19-decision-gated-rag-design.md`

## How we work

1. You approve this plan, which is the list of steps.
2. Before each step, I explain how I'll do it: what I'll build, the tools I'll
   use, and how we'll know it worked. You approve it, ask questions, or push
   back. Nothing gets built until you say yes.
3. After each step, I show you the result: a number, a screenshot, or a
   trace. We only move on once it holds up.

Every step has a **why** and an **interview term**, so you can explain each
piece yourself.

**Build locally first, then move it to AWS (step 8).** Running it on your
laptop is free and quick to change. AWS costs money for every hour it's
running, so we only go there once the system works.

## The steps

### Step 0: Setup and safety checks ✅ done 2026-11-24
Results: Decisions hello call works (needs `api_version="v1beta"`).
FinanceBench is CC-BY-NC-4.0. AWS account 354454791036, us-east-2, on the
paid plan. A $20 monthly budget `sec-decision-rag` counts cost before
credits and emails alerts at 50%, at 80%, and when the forecast passes 100%.

- **What:** set up the project folder, Python and LangGraph, and get a Gemini
  API key on the paid Tier 1. Confirm the FinanceBench license. Show you the
  AWS account number and Region so you can OK them. Set up a budget alarm.
- **Why:** if the wrong account, a missing key or a license problem shows up
  on day 5, the week is gone.
- **Done when:** a "hello" call to the Decisions API returns a probability,
  and you've confirmed the AWS account.

### Steps 1–3 ✅ done 2026-11-24
- **Data:** 150 questions over 84 filings (166 MB, 12,013 pages). Split
  51 dev / 99 test (seed 42, 17/33 per question type). Test file locked by
  sha256.
- **Ingestion:** pymupdf4llm Markdown (layout model capped to 2 threads per
  worker after the laptop overheated). 19,251 chunks of ≤3,200 chars that
  never cross a page, each with a company/filing/year/page header. NVIDIA
  embeddings at 1,536 dims, HNSW index. The safety filter rejected 32 chunks,
  none of them gold pages.
- **Retriever:** Nemotron Lightning rewriter (reasoning off) plus hybrid
  pgvector and full-text search, merged with RRF k=60, with a company
  filter.
- **Dev results (51 questions), normal mode:** Recall@5 **55%**, @20
  **86%**, @50 **100%**. Without the company filter: 41% / 86% / 98%.
  Oracle filing: 71% / 94% / 98%. The rewriter picked the right company on
  50/51; the 51st question names no company and correctly gets null.
- Fix found on dev: the rewriter had guessed "Microsoft" for a question that
  names no company, and the filter hid the gold page. The prompt now says
  "only if named; never guess".
- Takeaway: the gold page is almost always in the top 50 but only about
  half the time in the top 5. That gap is what the Decision Gate (Step 4)
  has to close.

### Locked retrieval pipeline (2026-11-24)

`secrag.retrieve.run_retrieval()` with `PIPELINE`:
1. Nemotron 3.5 Lightning rewrites the question: v2 finance prompt,
   structured output (company is an enum), year guard.
2. Hybrid search on the rewritten query **and** the original question,
   merged with RRF, top 50, plus a small boost for the question's year.
3. **No company filter.**
4. `nvidia/nemotron-3.5-rerank-8b` reranks the 50 in one call.

Dev (51 questions): **Recall@5 92%, @20 98%, @50 98%**, ~3–4.5 s per
question, $0 (NIM free tier).

Alternatives tested and rejected (details in `docs/findings-log.md`):
- Super VL as the rewriter: tied, ~15x slower.
- Top-100 pile with 2 × 50 parallel calls: same scores, 2x the tokens.
- 4 × 25 parallel: no faster (tail latency).
- Company filter on: 86% vs 92% top-5 after reranking.

What this means for the experiment: a free classic reranker already gets
92% top-5, so this is the bar the Decisions API (D3) must beat or match
more cheaply. It becomes the **D1** config.

### Ranking vs gating decisions (2026-11-24)

- **Ranking showdown** (same frozen 50 pages): Decisions top-1 69% vs
  reranker 59%, top-5 92% each, head-to-head 12–7 (p = 0.36, not
  conclusive). Decisions cost $0.0046 per question billed.
  **Decision (user): keep the Nemotron reranker for ordering. Don't use
  Decisions as the ranker in the main pipeline.** The showdown numbers stay
  as the D3-ranking result.
- **Sufficiency gate:** one Decisions `noul` call on the reranked top 5,
  "taken together, enough to answer?" AUROC 0.94 on dev.
  **Cut-off 0.7 (user's choice):** 2/51 wrong "enough", 14/51 unneeded
  retries. Cost ~$0.0004 per question, ~0.3 s.
  Code: `secrag.decisions.check_sufficiency()`, `SUFFICIENCY_THRESHOLD = 0.7`.
- The pipeline taking shape is **D4**: reranker orders, Decisions gates.

### Gate design: widening rounds (user's idea, 2026-11-24)

When the gate says "not enough", the agent first reads further down the
reranked list it already has. Rewriting the query comes only after that.
- **Why:** the gold page is in the top 5 for 92% of dev questions and in
  the top 20 for 98%. So a "not enough" usually means the page is at
  ranks 6–20. A new query only helps the last 2%, which weren't even in
  the top 100. A round costs ~0.3 s and ~$0.0004. A rewrite + search +
  rerank costs 3–4 s.
- **One round = one Decisions call.** Input: the carried pages plus the
  next 5 from the reranked list. Questions: one yes/no per new page ("is
  this page useful?") and one for the whole set ("is this enough?"). The
  shared pages are billed once.
- **Carry rule:** drop a page only if it scores under the drop cut-off.
  Keep everything else. A low score is a trustworthy "no", while a high
  score is a generous "yes", so the rule only throws out pages it's sure
  about.
- **Stop:** "enough" at 0.7 or above goes to the writer. After 4 rounds
  (ranks 1–20) the agent does one query retry, then the page-image
  fallback, then abstains. Ranks past 20 add nothing (top 20 = top 50 =
  98%).
- **Drop cut-off, counted on the saved ranking-showdown scores** (75 gold
  pages across 49 dev questions, 2,475 other pages):

  | Drop pages under | Gold pages thrown out | Questions that lose every gold page | Other pages carried (per 50) |
  |---|---|---|---|
  | 0.1 | 0 | 0 | 22.7 |
  | **0.2** | **0** | **0** | **12.9** |
  | 0.3 | 3 | 0 | 8.5 |
  | 0.5 | 8 | 1 | 3.9 |
  | 0.7 | 17 | 7 | 1.8 |

  **Locked: 0.2** (user's OK, 2026-11-24). It is the highest cut-off that
  loses no gold page; the lowest gold score was 0.21. At 0.3, 3 gold pages
  go, which hurts questions that need two pages. A "pass at 0.7" rule
  would strand 7 of 49 questions.
- Caveats: these scores came from one call judging 50 pages at once, and
  rounds judge 5 at a time, so scores may shift. The 0.7 "enough" cut-off
  was set on plain 5-page sets. Both get checked in the Step 4 dev traces.
  Every extra round is another chance at a wrong "enough", so we count
  those too.
- **Kept pages are not re-scored** in later rounds, so a needed page can't
  be dropped just because a better one shows up.
- **What the writer reads (locked 2026-11-24):** the kept pages, sorted by
  their Decisions page score with the best first, capped at the top 10.
  A plain Python function does the sorting and the cap, not a model.
  - **Why:** models pay most attention to the start of their input (term:
    "lost in the middle"), and loosely related pages can pull the writer
    toward the wrong number. The fact check still checks every claim.
  - Writer time is measured in the Step 4 traces. If it's too slow for a
    live demo, the cap gets tightened.
- **Term:** adaptive retrieval, progressive context expansion.

### Calculator tool (user's yes, 2026-11-24)

The writer never does arithmetic itself.
1. It pulls out each number it needs, tagged with its page, e.g.
   `revenue = 34229 (P6)`, `capex = 1749 (P6)`.
2. It names the formula using those names, e.g. `capex / revenue * 100`.
3. A plain Python function computes the result. It parses the formula with
   `ast` and allows only numbers, the named inputs, `+ - * /`, brackets and
   `round`. It never uses `eval()`, so a model can't run code through it.
   An unknown name or a divide by zero returns an error, and the writer gets
   one retry.
4. The writer puts the result in the answer. The trace logs the inputs, the
   formula and the result.
- The fact check checks each pulled-out number against its cited page, so a
  wrong input is caught as well as wrong maths.
- **Why:** many FinanceBench questions are ratios, % changes or sums, and
  models often get multi-step maths slightly wrong.
- **Term:** tool use, program-aided reasoning.

**Formula library (user's yes, 2026-11-24).** About 20 named finance tools
with fixed formulas, such as `gross_margin(revenue, cost_of_goods)`. The
writer picks a tool and fills in the numbers; it can't change the
definition.
- **Source:** a standard finance reference (CFA-curriculum-style
  definitions), cited in the code. The list is **never** drawn from the
  FinanceBench questions, so the tools can't quietly fit the benchmark.
- **Coverage:** margins (gross, operating, net), % change and growth,
  current and quick ratio, debt to equity, ROA and ROE, inventory /
  receivables / payables turnover and days, free cash flow, EBITDA, and
  similar standard ratios.
- **Who wins:** if the question gives its own definition, or the ratio isn't
  in the library, the writer uses the general calculator above.
- Every tool call logs its name, inputs with pages, and result to the trace.

### Step 1: Get the test data
- **What:** download the FinanceBench open sample (150 questions and their
  PDFs). Split it with a fixed seed into 50 **dev** questions for tuning and
  100 **test** questions. The test questions stay unused until step 7.
- **Why:** tuning on the same questions you report on is cheating, even by
  accident. Locking the test set away early prevents it.
- **Term:** held-out test set, data leakage.
- **Done when:** both files exist, and the split can be recreated exactly.

### Step 2: Ingestion (turn PDFs into searchable pieces)
- **What:** for each PDF, pull out the text of every page with tables kept
  intact, save a picture of each page, and cut the text into chunks that
  never cross a page boundary. Each chunk becomes an embedding and goes into
  Postgres with pgvector, running locally in Docker.
- **Why:** search needs small labelled pieces. Keeping one page per chunk
  means we can check exactly against FinanceBench's "the answer is on page X".
- **Term:** chunking, embeddings, vector store.
- **Done when:** a chunk and page count for every filing, and you spot-check
  a few chunks against the real pages, tables included.

### Step 3: The retriever (first real number)
- **What:** hybrid search, which combines meaning search (pgvector) with
  keyword search (Postgres full-text) and merges the two lists.
- **Why:** meaning search misses exact terms like "EBITDA FY2022", and
  keyword search misses paraphrases. Together they catch more.
- **Term:** hybrid retrieval, reciprocal rank fusion (RRF).
- **Done when:** our first metric, **Recall@50** on dev: how often the right
  page appears in the top 50 results at all. Every later step depends on
  this number.

### Step 4: The agent graph, with Decisions as the decider (D3)
> **Updated 2026-11-24:** built in the D4 shape (reranker orders, Decisions
> gates) with the widening-rounds gate above. The text below is the
> original D3 plan.
>
> **Code written 2026-11-24, offline tests pass (21), not yet run on real
> questions.** Files: `secrag/agent.py` (LangGraph graph), `gate.py`,
> `writer.py`, `formulas.py`, `factcheck.py`, `prices.py`;
> `scripts/run_agent.py` (dev traces); `tests/test_step4_offline.py`.
> Build notes:
> - Fact-check cut-off starts at 0.5 (provisional); it is tuned on dev in
>   Step 6.
> - The fallback sends whole pages (full page text plus a page image) to the
>   Decisions gate. The writer reads the whole-page **text** only; Mistral
>   doesn't get the images.
> - A query retry runs the gate on fresh pages only (labels P51+); pages
>   kept in the first pass aren't carried into the retry.
> - Not yet confirmed: that NIM's Mistral accepts strict `json_schema`
>   output. If it doesn't, the reply is parsed from text and the Python
>   checks catch bad shapes.

- **What:** build the LangGraph graph in this order: Query Rewriter → Hybrid
  Retriever → Decision Gate (one Decisions call scores every chunk and asks
  "is this enough?") → Synthesizer (Gemini Flash writes the answer with page
  citations) → Faithfulness Check (one Decisions call asks "is each claim
  backed?"). Add the retry loop, the page-image fallback and "I'm not sure".
- **Why:** this is the agent itself. Building it with one decider first
  keeps it simple before we make the deciders swappable.
- **Term:** stateful graph, conditional edges, Corrective RAG, Self-RAG,
  abstention.
- **Done when:** we run 5 to 10 dev questions and read the traces together:
  every decision, its probability, its cost and its time.

### Step 5: Benchmark harness and grader
- **What:** a script that runs the agent over a question set, saves every
  trace, and has a separate grader model (Claude, never Gemini) mark each
  answer right or wrong. You hand-check about 30 of the grades.
- **Why:** without a trustworthy grader, every number afterwards is noise.
  Your hand-check proves the grader is trustworthy.
- **Term:** eval harness, LLM-as-judge, judge-human agreement.
- **Done when:** a full dev run produces a results table, and we know how
  often the grader agrees with you.

### Step 6: The other deciders (D0, D1, D2, D4)
- **What:** make the decision points swappable and add the rest:
  - **D0:** no checks at all
  - **D1:** Cohere Rerank via Bedrock
  - **D2:** Gemini Flash used as a yes/no judge
  - **D4:** Cohere Rerank plus Decisions' checks

  Tune the thresholds (how many chunks to keep, when to abstain) on dev only.
- **Why:** this is the experiment. Same car, same track, different engines.
- **Term:** ablation, baselines, hyperparameter tuning on a dev split.
- **Done when:** all five configs run on dev, and the thresholds are frozen
  in writing.

### Step 7: The real test run and the charts
- **What:** run each config once on the 100 locked test questions. Make the
  headline charts:
  - cost vs. accuracy, with error bars
  - speed per node
  - calibration diagram
  - coverage vs. accuracy
  - a gallery of 3 to 5 failures
- **Why:** this is the finding you'll talk about in interviews.
- **Term:** bootstrap confidence intervals, ECE / reliability diagram,
  selective prediction.
- **Done when:** a results page with the real numbers, which you can explain
  out loud.

### Step 8: Deploy to AWS
- **What:** CDK code that builds everything with one command:
  - S3 for the PDFs, page images and traces
  - a small Postgres with pgvector
  - the agent as a FastAPI service on Fargate
  - Secrets Manager for the API keys
  - a CloudWatch dashboard
  - the budget alarm

  Load the data in, then test it live.
- **Why:** a link an interviewer can click beats a GitHub repo, and the
  system design round asks how it runs in the cloud.
- **Term:** infrastructure as code, containers, observability.
- **Done when:** `/ask` answers live from AWS, the dashboard shows real
  traffic, and we've tested that the one-command teardown works.

### Step 9: Web page and results page
- **What:** a small page with:
  - an ask box
  - a dropdown to switch deciders
  - the answer, with citations you can click to see the real filing page
  - a fold-out trace showing every decision's probability
  - the benchmark results page
- **Why:** it's what interviewers actually look at.
- **Done when:** you can demo it end to end with the deciders side by side.

### Step 10: README and interview prep
- **What:** a README with the finding, the charts, how to run it, how to
  tear it down, and credit to Patronus AI. Also a one-page cheat sheet: the
  2-minute pitch, likely interview questions and answers, and the plain word
  for each technical term.
- **Why:** the project only helps you if you can explain it under pressure.
- **Done when:** you can give the pitch and answer the 5 hardest questions
  without notes.

## How each step gets done (draft for bulk approval)

**Step 1, data.** Download the question file (0.9 MB) and the
document-info file (0.1 MB) from github.com/patronus-ai/financebench. Then
download only the PDFs those questions use, out of 368 (672 MB in total).
Split 50 dev / 100 test with seed 42, keeping question types in the same
proportions in both. Hash the test file. `scripts/get_data.py` reruns all
of it.

**Step 2, ingestion.**
- PyMuPDF pulls the text out of each page, with tables kept as Markdown
  (pymupdf4llm).
- Each page is rendered to a 150-dpi PNG.
- Chunks are about 800 tokens with a 100-token overlap, and never cross a
  page.
- Storage is Postgres 17 + pgvector in Docker, holding chunk text, the
  embedding, a full-text index, company, year, filing type, page number and
  the image path.
- Everything is embedded twice: NIM `nemotron-3.5-embed-8b` (free) and
  Gemini embedding (about $2–4, estimated). Step 3 picks the winner.

**Step 3, retriever.**
- Meaning search (top 100) plus keyword search (top 100), merged with RRF
  (k=60).
- Company and year filters come from the Nemotron Lightning rewriter.
- Recall@5 / @20 / @50 is measured on dev for both embedding models, in
  normal and oracle-document mode.
- **Checkpoint:** you pick the embedding model from the numbers.

**Step 4, agent (D3).**
- LangGraph `StateGraph` with the design's nodes and loops.
- The gate is one Decisions call: up to 50 chunks scored 0–3, plus a yes/no
  "is this enough?", with page images for the top 3 table pages.
- Faithfulness is one Decisions call with one yes/no per claim, plus a
  contradiction check.
- Every call logs its tokens, price and time into the trace.
- A price table with a source link for every model gets built here.
- **Checkpoint:** we read 5–10 dev traces together.

**Step 5, harness and grader.**
- An async runner shares a rate limiter across both NIM keys (80
  requests/min), with retries and saved progress so a crash doesn't restart
  the run.
- Traces are saved as JSON.
- The grader prompt allows numeric tolerance for rounding and units.
- Nemotron 3 Ultra and Kimi K3.1 Pro both grade the dev run.
- **Checkpoint:** you label 30 answers in a small local page I make; the
  grader that agrees with you most wins.

**Step 6, other deciders.**
- D0: none. D1: Cohere Rerank 3.5 via Bedrock. D2: Gemini Flash yes/no
  judge. D4: Cohere plus Decisions gates.
- Thresholds (keep-N, sufficiency, abstain) are tuned on dev with a small
  grid search, then frozen in `config/frozen.yaml`.
- May need you to switch on Cohere access in the Bedrock console.

**Step 7, test run and charts.**
- Each config runs once on the 100 test questions.
- 1,000-resample bootstrap confidence intervals.
- Calibration (ECE) over 10 bins.
- Charts made with matplotlib.
- A failure gallery.
- Estimated model spend is under $5 (Decisions and Gemini cents, Cohere
  about $0.40, NIM free).

**Step 8, AWS.** CDK in Python, sized to stay under the $20 budget:
- **Lambda behind a function URL instead of Fargate + load balancer.** A
  load balancer costs about $16 a month even when idle.
- **Aurora Serverless v2 with auto-pause to zero, reached through the Data
  API.** No VPC and no NAT gateway (about $32 a month) are needed.
- S3 holds the page images and traces.
- Keys live in SSM Parameter Store (free).
- CloudWatch dashboard.
- Trade-off: the first question after the database has been idle waits
  about 15 s while it wakes up.
- Teardown is tested with `cdk destroy`.
- **Checkpoint:** a cost estimate before the first deploy, and a stop if
  `cdk bootstrap` hits a permission wall.

**Step 9, web page.**
- Plain HTML + JS, no framework, on S3 + CloudFront.
- An ask box, a decider dropdown, answers with clickable citations to page
  images, a fold-out trace, and the results page.

**Step 10, wrap-up.**
- README: the finding, charts, how to run it, how to tear it down, credit
  to Patronus.
- `docs/interview-cheatsheet.md`: the 2-minute pitch, 10 hard questions and
  their answers, and the term glossary.

## Model lineup (locked 2026-11-24)

The rule: big model where the job needs reasoning, small model for short
extraction jobs. Every call's input, output and reasoning tokens are counted
and priced at the model's published per-token price, so NIM models sit on the
same cost chart as everything else.

| Job | Model | Type of job |
|---|---|---|
| Writing answers (Synthesizer) | NIM `nvidia/nemotron-3.5-super-vl-120b-a12b`, reasoning off (changed 2026-11-24 by the user; Mistral Large 4 dropped after the dev trial: 2–12 min per answer, unparseable replies, ~15x the list price) | needs reasoning |
| Rewriting questions, pulling out company and period | NIM `nvidia/nemotron-3.5-lightning-30b-a3b`, reasoning off | short extraction |
| Grader | NIM Nemotron 3 Ultra or Kimi K3.1 Pro, picked at Step 5 by agreement with hand-checks. Never Mistral, which writes the answers | judging |
| D2 judge (the "regular LLM" rival) | Gemini Flash | part of the experiment |
| D3 / D4 gates | `gemini-decision-1` | part of the experiment |
| D1 / D4 reranker | Cohere Rerank via Bedrock | part of the experiment |
| Embeddings | NIM `nvidia/nemotron-3.5-embed-8b` at 1536 dims (decided 2026-11-24, see below) | retrieval |

### Embedding decision (2026-11-24)

Both models embedded the same 10,344 chunks from 48 filings. The test used
the same 31 dev questions and identical search (rewriter, keyword search,
company filter). Only the embedding model changed.

| Normal search | Recall@5 | Recall@20 | Recall@50 |
|---|---|---|---|
| NVIDIA nemotron-3.5-embed-8b | **52%** | 77% | 97% |
| Gemini gemini-embedding-001 | 48% | 77% | **100%** |

- Head to head, NVIDIA ranked the gold page higher on 15 questions and
  Gemini on 10, with 6 ties. The median gold rank was 5 for NVIDIA and 6 for
  Gemini.
- The 4-point gap is one question out of 31, so this is effectively a tie.
- **Chose NVIDIA:** it's equal or better on top-5 (what the agent reads) and
  it's free. Gemini would cost about $0.80 more for the rest of the corpus
  plus a cost on every question.
- Caveat: NVIDIA's safety filter rejected 20 of 10,344 chunks (0.2%), and
  none were gold evidence pages. Rejected chunks are still reachable through
  keyword search. Their ids are in `data/embed_skipped_nim.txt`.
- Gemini spend for this comparison was about $0.90, estimated at $0.15 per
  1M tokens. The `emb_gemini` column is kept for reference but not filled
  for the last 36 filings.
- Not tested: the newer `gemini-embedding-2`. It returns one combined
  vector per request instead of one per text, so it would need ~19K
  separate calls. Skipped by choice on 2026-11-24.
- Interview line: "I compared two embedding models on my own data; they
  tied on ranking, so I chose the free one."

Notes from the 2026-11-24 test (one call each, free endpoint):
- Lightning took 2.3 s. 472 of its 481 output tokens were hidden reasoning,
  so reasoning must be off for short jobs.
- Mistral took 20.8 s. Its speed gets re-measured on real questions in
  Step 4, and if it's too slow for the demo we revisit the choice with you.
- Mistral slipped a fact ($394.3B) into a rewritten query unasked. This is
  another reason the rewriter is the small, strictly-prompted model.
- Before Step 4: a price table with a source link for every model.
- Fallback: a setting switches the answer writer to Gemini Flash if NIM is
  down during a live demo.

## If the week runs short, cut in this order (my proposal)

1. Polish on the web page (keep it plain)
2. The CloudWatch dashboard (logs still go to CloudWatch)
3. D4, the mixed config
4. The live decider dropdown

**Never cut:** the test split discipline, the grader check, or the cost
vs. accuracy chart. Those are the project.

## Still open for you

- ~~Total budget~~ Decided 2026-11-24: **$20 AWS budget alarm**. The grader
  runs on NVIDIA NIM (free, 2 keys × 40 requests/min), so no paid grader.
  The exact NIM model gets confirmed with you at Step 5.
- **The cut order above.** OK it, or change it.
- **Cost counting (user's rule, 2026-11-24):** every call is priced at
  its model's published per-token price, even on the NIM free tier where
  nothing is charged. So far only Decisions has a price in the code
  (`secrag/decisions.py`); the price table with a source for every NIM
  model gets built before Step 4.
- ~~Calculator tool~~ Decided 2026-11-24: **added to Step 4** (see the
  calculator section under the gate design).
- ~~Benchmark budget and D1~~ Decided 2026-11-25 (user):
  - **$5 billed in total for Steps 5–7.** Stop and ask before going over.
  - **D1 = the Nemotron reranker** (`nvidia/nemotron-3.5-rerank-8b`), not
    Cohere via Bedrock, so Steps 5–7 need no AWS.
  - Steps 5–7 are built by a Gemini coding agent from
    `docs/handoff/benchmark-steps-5-7.md`.
