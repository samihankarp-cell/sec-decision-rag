// DEMO DATA ONLY. Illustrative figures, not taken from the filings.
// Shape mirrors agent.ask(): {outcome, answer, reason, trace[], total_ms, total_cost}
// plus `pages` (the gate's view of each page) for the evidence panel.

export const DEMO_RUNS = [
  {
    id: "Q-0142",
    question: "What is 3M's FY2022 quick ratio, and does it suggest healthy liquidity?",
    company: "3M", decider: "D4",
    outcome: "abstained",
    answer: "I can give the checked figure but not the conclusion. Quick ratio FY2022: 0.85 [P1].",
    reason: "fact check failed twice: \"suggests healthy liquidity\" contradicts the filing (0.84)",
    total_ms: 14820, total_cost: 0.0213,
    pages: [
      { label: "P1", doc: "3M 10-K 2022 · Balance sheet", page: 47, score: 0.91, status: "kept" },
      { label: "P2", doc: "3M 10-K 2022 · Liquidity and capital", page: 52, score: 0.78, status: "kept" },
      { label: "P3", doc: "3M 10-K 2022 · Notes: inventories", page: 81, score: 0.44, status: "kept" },
      { label: "P4", doc: "3M 10-Q Q3 2022 · Balance sheet", page: 5, score: 0.12, status: "dropped" },
      { label: "P5", doc: "3M 10-K 2021 · Balance sheet", page: 49, score: 0.08, status: "dropped" },
    ],
    trace: [
      { node: "rewrite", model: "nemotron-lightning", ms: 640, cost: 0.0001, detail: "query: 3M 2022 current assets inventories current liabilities balance sheet" },
      { node: "rerank", model: "nemotron-3.5-rerank-8b", ms: 910, cost: 0.0004, detail: "50 candidates → reranked" },
      { node: "gate", model: "decisions", ms: 2300, cost: 0.0031, rounds: [
        { round: 1, sent: 5, enough: 0.72, dropped: 2 },
      ] },
      { node: "write", model: "nemotron-3.5-super", ms: 5200, cost: 0.0094,
        calc: { id: "c1", formula: "(current_assets − inventories) / current_liabilities",
                inputs: { current_assets: 14688, inventories: 4250, current_liabilities: 12257 }, value: 0.85, unit: "x" } },
      { node: "fact_check", model: "decisions", ms: 1900, cost: 0.0028, detail: "contradiction 0.84 on the conclusion → rewrite" },
      { node: "write", model: "nemotron-3.5-super", ms: 2600, cost: 0.0041, detail: "second draft, same conclusion" },
      { node: "fact_check", model: "decisions", ms: 1270, cost: 0.0014, detail: "failed again" },
      { node: "abstain", detail: "kept only the checked figure" },
    ],
  },
  {
    id: "Q-0138",
    question: "Did any Foot Locker board nominee get substantially more votes against than the others in 2022?",
    company: "Foot Locker", decider: "D4",
    outcome: "answered",
    answer: "Yes. One nominee received noticeably more votes against than the rest of the slate, though every nominee was still elected [P1]. The other nominees' against-votes were in a narrow, similar range [P1].",
    total_ms: 9640, total_cost: 0.0127,
    pages: [
      { label: "P1", doc: "Foot Locker 8-K 2022-05-20 · Item 5.07 vote results", page: 2, score: 0.96, status: "kept" },
      { label: "P2", doc: "Foot Locker DEF 14A 2022 · Board nominees", page: 11, score: 0.38, status: "kept" },
      { label: "P3", doc: "Foot Locker 10-K 2022 · Directors", page: 64, score: 0.15, status: "dropped" },
    ],
    trace: [
      { node: "rewrite", model: "nemotron-lightning", ms: 590, cost: 0.0001, detail: "query: annual meeting director election votes against · company: none guessed" },
      { node: "rerank", model: "nemotron-3.5-rerank-8b", ms: 870, cost: 0.0004, detail: "50 candidates → reranked" },
      { node: "gate", model: "decisions", ms: 2050, cost: 0.0027, rounds: [ { round: 1, sent: 5, enough: 0.88, dropped: 1 } ] },
      { node: "write", model: "nemotron-3.5-super", ms: 4400, cost: 0.0078, detail: "yes/no check passed · 2 citations" },
      { node: "fact_check", model: "decisions", ms: 1730, cost: 0.0017, detail: "all claims supported" },
      { node: "answer" },
    ],
  },
  {
    id: "Q-0131",
    question: "How much did Ulta Beauty pay in dividends in FY2023?",
    company: "Ulta Beauty", decider: "D4",
    outcome: "abstained",
    answer: "The filings I can search don't show enough evidence to answer this.",
    reason: "not enough evidence after all searches (best 0.41)",
    total_ms: 18310, total_cost: 0.0164,
    pages: [
      { label: "P1", doc: "Ulta 10-K 2023 · Stockholders' equity", page: 58, score: 0.41, status: "kept" },
      { label: "P2", doc: "Ulta 10-K 2023 · Cash flows", page: 55, score: 0.33, status: "kept" },
      { label: "P3", doc: "Ulta 10-K 2023 · Share repurchases", page: 31, score: 0.29, status: "kept" },
      { label: "P4", doc: "Ulta 10-K 2023 · Market for equity", page: 29, score: 0.18, status: "dropped" },
    ],
    trace: [
      { node: "rewrite", model: "nemotron-lightning", ms: 610, cost: 0.0001, detail: "query: Ulta Beauty 2023 dividends paid cash flow financing" },
      { node: "rerank", model: "nemotron-3.5-rerank-8b", ms: 900, cost: 0.0004, detail: "50 candidates → reranked" },
      { node: "gate", model: "decisions", ms: 6100, cost: 0.0071, rounds: [
        { round: 1, sent: 5, enough: 0.31, dropped: 2 },
        { round: 2, sent: 5, enough: 0.36, dropped: 3 },
        { round: 3, sent: 5, enough: 0.39, dropped: 4 },
        { round: 4, sent: 5, enough: 0.41, dropped: 4 },
      ] },
      { node: "retry_query", model: "nemotron-lightning", ms: 1500, cost: 0.0005, detail: "new query: dividends declared per share cash dividends stockholders" },
      { node: "gate", model: "decisions", ms: 3600, cost: 0.0049, rounds: [ { round: 1, sent: 5, enough: 0.38, dropped: 3 } ] },
      { node: "fallback", model: "decisions", ms: 2300, cost: 0.0034, detail: "page-by-page check, best 0.41 < 0.7" },
      { node: "abstain", detail: "said so instead of guessing" },
    ],
  },
];

export const EXAMPLES = [
  "What is 3M's FY2022 quick ratio?",
  "Did any Foot Locker nominee get far more votes against?",
  "How much did Ulta Beauty pay in dividends in FY2023?",
];
