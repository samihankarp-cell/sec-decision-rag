// The one seam between the page and the backend.
// Set window.SECRAG_API = "http://localhost:8000" (see index.html) to use a real
// server. It must answer POST {base}/ask with body {question, decider} and return
// the same JSON shape as a DEMO_RUNS entry (see mock-data.js).

import { DEMO_RUNS } from "./mock-data.js";

export const isDemo = () => !window.SECRAG_API;

export async function ask(question, decider = "D4") {
  if (!isDemo()) {
    const res = await fetch(`${window.SECRAG_API}/ask`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, decider }),
    });
    if (!res.ok) throw new Error(`Server error ${res.status}`);
    return res.json();
  }
  return demoAnswer(question);
}

const words = (s) => new Set(s.toLowerCase().match(/[a-z0-9]+/g) || []);

function demoAnswer(question) {
  const q = words(question);
  let best = null, bestHits = 0;
  for (const run of DEMO_RUNS) {
    const hits = [...words(run.company)].filter((w) => q.has(w)).length;
    if (hits > bestHits) { best = run; bestHits = hits; }
  }
  if (best) return structuredClone(best);
  return {
    id: "Q-DEMO", question, company: "", decider: "D4", outcome: "abstained",
    answer: "Demo mode has recorded runs for three sample questions only (3M, Foot Locker, Ulta Beauty). Connect the backend to ask anything.",
    reason: "no backend connected", total_ms: 0, total_cost: 0, pages: [],
    trace: [{ node: "abstain", detail: "no recorded run for this question" }],
  };
}
