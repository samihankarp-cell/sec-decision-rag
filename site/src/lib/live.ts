import type { Run } from "@/data/runs";

/**
 * The live agent on AWS (infra/main.tf). A question takes 30-60 s and API Gateway
 * cuts requests at 30 s, so it is a job: POST /ask returns a job id, then GET
 * /jobs/{id} is polled until the job is done. Unset NEXT_PUBLIC_SECRAG_API keeps
 * the site on recorded runs only.
 */
export const API_BASE = (process.env.NEXT_PUBLIC_SECRAG_API ?? "").trim().replace(/\/+$/, "");
export const isLive = () => API_BASE !== "";

export type Mode = "careful" | "always";
export const MAX_QUESTION = 500;

export type Progress = { node: string; detail: string; ms: number };
export type Job = {
  job_id: string;
  status: "queued" | "running" | "done" | "error";
  steps: Progress[];
  result?: Run;
  error?: string;
};

/** Same rule as the API (1-500 characters after trimming). Returns an error message or null. */
export function checkQuestion(q: string): string | null {
  const t = q.trim();
  if (!t) return "Type a question first.";
  if (t.length > MAX_QUESTION) return `Keep it under ${MAX_QUESTION} characters.`;
  return null;
}

type Fetch = typeof fetch;

async function readJson(res: Response): Promise<Record<string, unknown>> {
  try {
    return (await res.json()) as Record<string, unknown>;
  } catch {
    return {};
  }
}

/** Starts a job. Throws an Error whose message can be shown to the visitor. */
export async function startJob(question: string, mode: Mode, f: Fetch = fetch, base = API_BASE): Promise<string> {
  const res = await f(`${base}/ask`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question: question.trim(), mode }),
  });
  const body = await readJson(res);
  if (res.status === 202 && typeof body.job_id === "string") return body.job_id;
  if (res.status === 429) {
    throw new Error(typeof body.message === "string" ? body.message : "The demo has reached today's question limit. Try again tomorrow.");
  }
  throw new Error(typeof body.message === "string" ? body.message : `The agent could not start (error ${res.status}).`);
}

export async function getJob(id: string, f: Fetch = fetch, base = API_BASE): Promise<Job> {
  const res = await f(`${base}/jobs/${encodeURIComponent(id)}`);
  if (!res.ok) throw new Error(`Lost track of the question (error ${res.status}).`);
  return (await res.json()) as Job;
}

/**
 * Polls until the job finishes, calling onUpdate with every new snapshot.
 * Gives up after `timeoutMs` (the agent itself stops at 300 s).
 */
export async function pollJob(
  id: string,
  onUpdate: (job: Job) => void,
  opts: { f?: Fetch; base?: string; intervalMs?: number; timeoutMs?: number; sleep?: (ms: number) => Promise<void>; signal?: AbortSignal } = {},
): Promise<Job> {
  const { f = fetch, base = API_BASE, intervalMs = 2500, timeoutMs = 330_000 } = opts;
  const sleep = opts.sleep ?? ((ms: number) => new Promise<void>((r) => setTimeout(r, ms)));
  const started = Date.now();
  let misses = 0;
  for (;;) {
    if (opts.signal?.aborted) throw new Error("Stopped.");
    await sleep(intervalMs);
    let job: Job;
    try {
      job = await getJob(id, f, base);
      misses = 0;
    } catch (e) {
      misses += 1;                       // a blip; give up after several in a row
      if (misses >= 4) throw e;
      continue;
    }
    onUpdate(job);
    if (job.status === "done" || job.status === "error") return job;
    if (Date.now() - started > timeoutMs) throw new Error("The agent took too long to answer. Try again.");
  }
}
