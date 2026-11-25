# Decision-Gated Corrective RAG over SEC Filings — Design

Date: 2026-11-19
Status: draft, awaiting approval

## 1. Intent and the why

A portfolio project for AI engineer interviews, with big tech as the main
target. It has to show the whole stack the candidate covers, working
together and live: agentic architecture, RAG, the Gemini Decisions API, and
deployment on AWS. It also has to answer the question every interviewer asks:
**"how do you know it works?"**

The project is two things:

1. **The track.** An agent that answers questions about SEC filings (10-Ks
   and 10-Qs, with tables and charts). It retrieves evidence, judges it,
   writes an answer, checks the answer against the evidence, and retries or
   abstains when it is unsure.
2. **The experiment, which is the real deliverable.** The same agent graph
   is run with different "deciders" plugged into its decision points: the
   Decisions API, a regular LLM used as a yes/no judge, a classic reranker,
   and no gate at all. Each run is measured on accuracy, cost, latency and
   calibration over a public benchmark.

The interview line: *"I tested whether a decision-only model can replace LLM
calls inside an agent. Here is the cost-vs-accuracy chart, and here is where
it broke."* A result where Decisions loses still counts as a valid finding.

### Background: Gemini Decisions API (verified 2026-11-19)

- Launched 2026-11-11. Model `gemini-decision-1`.
- Endpoint: `POST https://generativelanguage.googleapis.com/v1beta/decisions`.
  Python SDK: `client.decisions.create(model, input, questions)` on
  `google-genai` ≥ 3.2 with `api_version="v1beta"`.
- Available only through Google AI Studio and the Developer API. It is not
  on Vertex/Cloud yet, so it is called from AWS with an API key.
- `input`: text, image, audio, video, or `document` (PDF) blocks.
  Limits: 262,144 tokens total, 50 MB of inline PDF.
- `questions`: 1 to 1,000 per request, keyed by name. Each question has one
  of three types:
  - `noul`: yes/no. Returns a probability between 0.01 and 0.99.
  - `choice`: 2 to 255 options. Returns a probability for each option.
  - `score`: ordered rubric levels. Returns a probability for each level and
    a weighted score.

  Every answer also carries a `confidence`.
- Pricing: $0.10 per 1M input tokens, and output is $0. The shared input is
  billed once per request; each question adds only its own tokens.
- Rate limits: the free tier allows 50K TPM and its data may be used by
  Google. Tier 1 allows 1M TPM. **Use Tier 1 for benchmark runs**, because
  sending PDF pages will exceed the free tier's TPM.
- Google claims 150–250 ms end to end, roughly flat from 1 to 100 questions.
  This is unverified and is one of the things the benchmark measures.
- Not supported: batch, context caching, function calling, structured
  output.

## 2. Goals, non-goals, anti-goals

**Goals**
- A live, clickable demo on AWS. It shows the answer, its citations (the
  actual filing page image), and the decision trace with a probability on
  every gate.
- A reproducible benchmark that produces a results page with charts and
  confidence intervals.
- Every component can be explained in one plain sentence plus its proper
  agentic or RAG term.
- Infrastructure as code, so the deploy is one command.

**Non-goals**
- The full 10K-question FinanceBench. The licensed set is out of scope.
- Fine-tuning any model.
- Multi-user accounts, auth, or production-scale traffic.
- Broad coverage of every SEC filing ever. The corpus is the benchmark's
  filings.

**Anti-goals** (failure even if everything technically works)
- Claims without numbers, such as "it's cheaper/better" with no measured
  comparison.
- Thresholds or prompts tuned on the same questions used to report results.
- A demo that falls apart on the first off-script interviewer question,
  either silently wrong or crashing. It must abstain gracefully instead.
- An AWS bill that keeps running after the interview season. Every service
  must scale to near zero or tear down cleanly.

## 3. Constraints

- **Timeline:** one-week speedrun.
- **Stack:** LangGraph is the candidate's agent framework. Python is used
  here because it is the standard language for AI engineer interviews
  (decided by Claude).
- **Data:** FinanceBench open sample (Patronus AI,
  github.com/patronus-ai/financebench). It contains 150 annotated questions
  in JSONL, with gold answers, evidence pages, and the source PDFs. The
  license reads non-commercial (reported as CC-BY-NC-4.0). Confirm the
  repo's license file before using it; a portfolio use fits non-commercial.
- **Small test set:** 150 questions means results must be reported with
  bootstrap confidence intervals, never as bare point estimates.

## 4. Approaches considered

| | Approach | Trade-off | Verdict |
|---|---|---|---|
| A | On-call incident copilot | Strong big-tech story, but incidents would have to be synthetic | Not chosen |
| B | Support-ticket triage agent | Real data, but the most common portfolio project | Not chosen |
| C | Decision-gated RAG plus a benchmark | Strongest evidence story, but more "study" than "product" | **Chosen** |
| C+ | C merged with the candidate's "Single-Pass CRAG for Multimodal Docs" brief | Adds multimodal PDFs and a concrete AWS stack; the brief lacked any comparison or metrics, and C supplies them | **Chosen as the final shape** |

The candidate picked C, then chose to merge it with the CRAG brief, with SEC
filings as the corpus. FinanceBench was chosen because it supplies a test
set with gold evidence pages, which saves building one in a one-week
timeline.

## 5. System design

### 5.1 Ingestion (offline, run once)

1. The FinanceBench PDFs go into **S3** (`raw/`).
2. An ingestion job runs for each PDF:
   - It extracts text for each page, with tables kept as Markdown where the
     parser can do it.
   - It renders each page to a PNG and stores it in S3 (`pages/`).
   - It chunks the page text. A chunk never crosses a page boundary, so every
     chunk maps to exactly one page. That makes recall against
     FinanceBench's evidence pages exact.
   - It embeds each chunk with a Gemini text embedding model.
   - It writes chunk text, the embedding, the company, filing type, fiscal
     period, page number, and the S3 page-image key to the vector store.
3. **Vector store:** PostgreSQL with `pgvector`, plus Postgres full-text
   search for the keyword half of hybrid retrieval. It was chosen over
   OpenSearch Serverless because OpenSearch has a high monthly floor cost,
   while Postgres can be tiny or paused (decided by Claude).

### 5.2 The agent graph (LangGraph, Python)

State: question, rewritten query, candidates, gate scores, answer, faithfulness
score, attempt count, and a trace of every decision with its probability,
tokens, cost and latency.

```
question
  → [Query Rewriter]      Gemini Flash. Normalizes the question and extracts
                          company / period filters.
  → [Hybrid Retriever]    pgvector + full-text, fused (e.g. RRF), top K≈50.
                          Metadata filters on company/period.
  → [Decision Gate]       ONE Decisions call. Input = the question plus the
                          top-K chunk texts, and page images for the top few
                          table-heavy candidates. Questions:
                            rel_<i>  score  0–3 relevance, one per chunk
                            sufficient  noul  "do the kept chunks answer it?"
                          Keep the top N≈5 by relevance.
       insufficient → attempt < 2 ? back to Query Rewriter (with a reason)
                                  : [Fallback: page-level retrieval]
  → [Synthesizer]         Gemini Flash. Writes the answer from the kept
                          evidence only, citing page numbers.
  → [Faithfulness Check]  ONE Decisions call. Input = the answer plus the
                          evidence. Questions:
                            claim_<j>  noul  "is claim j supported?"
                            contradiction  noul
       unsupported → retry once, else ABSTAIN ("not confident; here's
                     what I found")
  → answer + citations + trace
```

**Splitting answers into claims** (Synthesizer output → `claim_<j>`
questions): the Synthesizer returns its answer as a list of short claims,
each tagged with its cited page, and these are joined for display (decided
by Claude). This avoids an extra LLM call.

**Fallback tool** (decided by Claude): page-level retrieval. Take the pages
of the best remaining candidates and send the whole page images to the gate.
This catches answers that live in a table the text chunker mangled.

### 5.3 The deciders (the experiment)

The same graph and the same retriever are used every time. Only the nodes
marked as decision points change:

| Config | Rerank | Sufficiency / faithfulness gates |
|---|---|---|
| **D0 – plain RAG** | none (retriever order) | none |
| **D1 – classic reranker** | cross-encoder reranker (e.g. BGE-reranker, or Cohere Rerank via Bedrock) | none |
| **D2 – LLM judge** | Gemini Flash prompted to output relevance and yes/no; parsed | Gemini Flash yes/no, parsed |
| **D3 – Decisions** | `gemini-decision-1` `score` | `gemini-decision-1` `noul` |
| **D4 – mixed** | same cross-encoder as D1 | `gemini-decision-1` `noul` |

The Synthesizer is identical in every config. Any accuracy difference
therefore comes from the deciders.

D4 exists to separate the reranking effect from the gating effect (decided
by Claude). Comparing D1 with D4 isolates the gates, and comparing D4 with
D3 isolates the reranker.

**D1 reranker** (decided by Claude): Cohere Rerank via Amazon Bedrock. It
is billed per request in dollars, so every config sits on the same cost
axis. A self-hosted model would have no comparable per-question price.

**Corpus scope** (decided by Claude): the agent searches the **whole
corpus** and is not told which filing the question is about. That is the
realistic setting and what the live demo does. The Query Rewriter's
company/period extraction is scored separately as filter accuracy. A
diagnostic "oracle document" mode (retrieval restricted to the gold filing)
is available as a harness flag. It separates "wrong filing" failures from
"wrong page" failures and is reported as a secondary table.

### 5.4 Benchmark protocol

- Split the 150 questions with a fixed seed: **50 dev / 100 test**. All
  thresholds (keep-N, sufficiency cutoff, abstain cutoff) and prompts are
  tuned on dev only. The test split is run once per config for the reported
  numbers.
- Each config runs over the test split, and the full trace of every run is
  stored as JSON in S3 plus a summary table.
- **Answer grading:** an LLM grader compares each answer to the gold answer,
  with numeric tolerance for figures such as rounding and units. The grader
  must not be the model under test (e.g. use Claude or GPT as the grader).
  Hand-check about 30 graded answers and report how often the grader agrees
  with the human.

### 5.5 Metrics

| Metric | Definition | Why it matters |
|---|---|---|
| Recall@5 | The gold evidence page is among the kept top-5 | Retrieval quality, isolated |
| Answer accuracy | Grader says correct (95% bootstrap CI) | User-visible outcome |
| Faithfulness | Share of claims supported by cited evidence | Hallucination rate |
| Abstention quality | Abstain rate, and accuracy on the answered subset | Shows the agent knows when it doesn't know |
| Cost / question | Sum of all model tokens × price, per node | Big tech runs this millions of times |
| Latency p50 / p95 | End to end and per node | Tail latency is what users feel |
| Calibration | ECE and a reliability diagram for gate confidence vs. actual correctness (D2 vs D3) | Whether confidence can drive decisions |

**Scoring abstentions** (decided by Claude):
- *Accuracy* counts an abstention as not correct, so it is penalised.
- *Selective accuracy* is accuracy on answered questions only, paired with
  *coverage*, the share of questions answered.
- For gated configs, sweeping the abstain threshold on the test split gives
  a coverage-vs-accuracy curve. Ungated configs (D0, D1) are single points
  at 100% coverage.
- The headline cost chart uses accuracy at the dev-tuned threshold.

**Ground truth for each metric** (decided by Claude):
- Rerank calibration and Recall@5: the relevance probability against
  whether a chunk sits on a FinanceBench gold evidence page.
- Sufficiency calibration: the sufficiency probability against whether the
  final answer was graded correct.
- Faithfulness: judged by the external grader model (not Gemini) for every
  config. D3's own faithfulness check is never used to score D3, which
  avoids circularity. About 30 claims are hand-labelled to report how often
  the grader agrees with the human.
- No claim-level calibration is reported, because FinanceBench has no claim
  labels.

**Headline charts**
1. Cost per question vs. accuracy, one point per config, with error bars.
2. A per-node latency breakdown.
3. A reliability diagram.
4. A failure gallery: 3–5 annotated cases where each config broke.

### 5.6 AWS deployment

- **S3**: raw PDFs, page images, benchmark traces, and the results page
  assets.
- **Ingestion**: a container task (Fargate or Lambda). The builder picks
  based on PDF parse time; the 15-minute limit decides.
- **Postgres + pgvector**: Aurora Serverless v2 (can scale low) or the
  smallest RDS instance. Builder's call on cost.
- **ECS Fargate**: a FastAPI service running the LangGraph agent, with
  endpoints `/ask` (answer + trace), `/config` (switch decider D0–D3 for
  live side-by-side), and `/health`. Behind an ALB, or App Runner if that is
  simpler.
- **Secrets Manager**: Gemini, grader and reranker API keys.
- **CloudWatch**: structured logs per node, custom metrics (cost, latency,
  gate confidence, abstentions), and one dashboard.
- **Front end**: a small static web UI on S3 + CloudFront. It has an ask box
  and a decider dropdown, and shows the answer with clickable citations that
  open the filing page image. A collapsible trace shows every gate's
  probability. A results page shows the benchmark charts.
- **IaC**: AWS CDK in Python, so one `cdk deploy` and one `cdk destroy`
  (decided by Claude).
- **Cost guardrails**: an AWS Budgets alarm, the Fargate service scaled to
  0–1 tasks, and a teardown documented in the README.

## 6. Interview vocabulary (plain words → proper term)

| Plain | Term |
|---|---|
| decides whether to search / where | router, conditional edge |
| re-sorts results by usefulness | reranking (cross-encoder vs. decision model) |
| checks it found enough, else retries | Corrective RAG (CRAG) |
| checks the answer against sources | faithfulness / groundedness check, Self-RAG |
| says "not sure" | abstention, selective prediction |
| confidence matches reality | calibration (ECE) |
| removing one part to see its effect | ablation |
| keyword + meaning search combined | hybrid retrieval, reciprocal rank fusion |

## 7. Left to the builder

- Chunk size and overlap, the PDF parser, and the embedding model and its
  dimensionality.
- K, keep-N and all thresholds, tuned on the dev split.
- The prompts for the rewriter, synthesizer, D2 judge and grader.
- Which classic reranker D1 uses.
- Lambda vs. Fargate for ingestion, and Aurora vs. RDS.
- The front-end framework. Keep it small.
- The day-by-day order within the week. Suggested: ingestion → graph on
  D3 → benchmark harness → D0/D1/D2 → AWS deploy → UI and results page.

## 8. Risks

- **PDF tables parse badly.** This is mitigated by the page-image fallback,
  and the failure gallery can turn it into a finding.
- **Decisions API is v1beta**, so its shape may change. Pin the SDK version.
- **A small test set gives wide confidence intervals.** State them honestly;
  they show rigor.
- **FinanceBench license**: confirm it is non-commercial and attribute
  Patronus AI in the README.
