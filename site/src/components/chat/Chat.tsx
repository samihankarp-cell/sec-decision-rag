"use client";

import { useEffect, useRef, useState } from "react";
import { runs, type Run } from "@/data/runs";
import { checkQuestion, isLive, MAX_QUESTION, pollJob, startJob, type Progress } from "@/lib/live";
import AnswerView from "./AnswerView";
import StepView from "./StepView";

type Turn = {
  n: number;
  question: string;
  company: string;
  run: Run | null;
  live: boolean;
  finished: boolean;
  progress: Progress[];
  error: string | null;
};

/** Real time each step took, compressed so a 45 second run replays in about eight. */
const pace = (ms: number) => Math.min(1500, Math.max(520, ms / 14));

/**
 * A chat with the agent. When NEXT_PUBLIC_SECRAG_API is set the visitor can type a question and
 * the live agent answers; either way the saved runs can be replayed.
 */
export default function Chat() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [shown, setShown] = useState(0);
  const [done, setDone] = useState(true);
  const [text, setText] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const abort = useRef<AbortController | null>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const counter = useRef(0);
  const live = isLive();

  const current = turns[turns.length - 1];
  const running = !!current && (current.live ? !current.finished : !done);

  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current);
      abort.current?.abort();
    },
    [],
  );

  useEffect(() => {
    scroller.current?.scrollTo({ top: scroller.current.scrollHeight, behavior: "smooth" });
  }, [shown, done, turns.length, current?.progress.length, current?.finished]);

  function replay(run: Run) {
    if (running) return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    counter.current += 1;
    setTurns((t) => [
      ...t,
      { n: counter.current, question: run.question, company: run.company, run, live: false, finished: true, progress: [], error: null },
    ]);
    setDone(false);
    if (reduced) {
      setShown(run.steps.length);
      setDone(true);
      return;
    }
    setShown(0);
    const tick = (i: number) => {
      timer.current = setTimeout(() => {
        setShown(i + 1);
        if (i + 1 < run.steps.length) tick(i + 1);
        else timer.current = setTimeout(() => setDone(true), 650);
      }, pace(run.steps[i].ms));
    };
    tick(0);
  }

  async function askLive(e: React.FormEvent) {
    e.preventDefault();
    if (running) return;
    const problem = checkQuestion(text);
    setFormError(problem);
    if (problem) return;
    const question = text.trim();
    counter.current += 1;
    const n = counter.current;
    const patch = (p: Partial<Turn>) => setTurns((ts) => ts.map((t) => (t.n === n ? { ...t, ...p } : t)));
    setTurns((ts) => [...ts, { n, question, company: "", run: null, live: true, finished: false, progress: [], error: null }]);
    setText("");
    const ctl = new AbortController();
    abort.current = ctl;
    try {
      const id = await startJob(question, "careful");
      const job = await pollJob(id, (j) => patch({ progress: j.steps ?? [] }), { signal: ctl.signal });
      if (job.status === "error" || !job.result) {
        patch({ finished: true, error: job.error ?? "The agent could not answer that one. Try another question." });
      } else {
        patch({ finished: true, run: job.result, company: job.result.company, progress: job.steps ?? [] });
      }
    } catch (err) {
      if (!ctl.signal.aborted) patch({ finished: true, error: err instanceof Error ? err.message : "Something went wrong. Try again." });
    }
  }

  function clear() {
    abort.current?.abort();
    if (timer.current) clearTimeout(timer.current);
    setTurns([]);
    setShown(0);
    setDone(true);
  }

  return (
    <div className="card overflow-hidden">
      <div className="flex items-center justify-between gap-3 border-b border-graphite px-5 py-3.5">
        <div className="flex items-center gap-3">
          <p className="text-[15px] font-[510] text-paper">Ask the agent</p>
          <span className="rounded bg-white/5 px-2 py-0.5 text-[12px] text-fog">{live ? "Live agent" : "Recorded runs"}</span>
        </div>
        <button type="button" onClick={clear} disabled={turns.length === 0} className="text-[13px] text-mist underline decoration-smoke underline-offset-4 hover:decoration-mist disabled:cursor-not-allowed disabled:opacity-40 disabled:no-underline">
          Clear
        </button>
      </div>

      <div ref={scroller} className="max-h-[620px] min-h-[300px] overflow-y-auto px-5 py-6" aria-live="polite">
        {turns.length === 0 && (
          <div className="mx-auto flex max-w-[52ch] flex-col items-center py-10 text-center">
            <p className="text-[17px] font-[510] text-paper">{live ? "Ask a question." : "Pick a question below."}</p>
            <p className="mt-2 text-[14px] leading-relaxed text-fog">
              {live
                ? "Type a question about a company's annual report (10-K), or replay one of the saved runs below. A live answer takes 30 to 60 seconds. "
                : ""}
              Each saved run is a real run of the agent on a FinanceBench question: what it searched for, the probability at every gate, and its answer or its refusal.
            </p>
          </div>
        )}

        <ol className="flex flex-col gap-8">
          {turns.map((t, idx) => {
            const last = idx === turns.length - 1;
            const steps = t.run?.steps ?? [];
            const stepsShown = last && !t.live ? shown : steps.length;
            const finished = t.live ? t.finished : last ? done : true;
            return (
              <li key={t.n} className="flex flex-col gap-5">
                <div className="rise ml-auto max-w-[85%] rounded-xl bg-obsidian px-4 py-3 text-[15px] leading-snug text-paper shadow-[inset_0_0_0_1px_var(--color-graphite)]">
                  {t.company && <p className="mb-1 font-mono text-[11px] text-ash">{t.company}</p>}
                  {t.question}
                </div>
                <div className="max-w-[760px]">
                  <ol className="flex flex-col" aria-label="What the agent did">
                    {steps.slice(0, stepsShown).map((s, i) => (
                      <StepView key={i} step={s} />
                    ))}
                    {t.live &&
                      !t.run &&
                      t.progress.map((p, i) => (
                        <li key={i} className="rise pb-2 text-[13px] text-fog">
                          <span className="font-mono text-[11px] text-ash uppercase">{p.node}</span> {p.detail}
                        </li>
                      ))}
                    {!finished && (
                      <li className="flex items-center gap-3 text-[13px] text-ash" aria-hidden>
                        <span className="h-2 w-2 animate-pulse rounded-full bg-fog motion-reduce:animate-none" />
                        Working…
                      </li>
                    )}
                  </ol>
                  {t.error && (
                    <p className="rise mt-4 text-[14px] text-paper" role="alert">
                      {t.error}
                    </p>
                  )}
                  {finished && t.run && <AnswerView run={t.run} />}
                </div>
              </li>
            );
          })}
        </ol>
      </div>

      <div className="border-t border-graphite px-5 py-4">
        {live && (
          <form onSubmit={askLive} className="mb-4">
            <div className="flex gap-2">
              <input
                value={text}
                onChange={(e) => setText(e.target.value)}
                maxLength={MAX_QUESTION}
                disabled={running}
                placeholder="e.g. Is Verizon a capital intensive business based on FY 2022 data?"
                aria-label="Your question"
                className="min-w-0 flex-1 rounded-lg bg-obsidian px-3.5 py-2.5 text-[14px] text-paper shadow-[inset_0_0_0_1px_var(--color-graphite)] outline-none placeholder:text-ash focus:shadow-[inset_0_0_0_1px_var(--color-fog)] disabled:opacity-50"
              />
              <button type="submit" disabled={running} className="rounded-lg bg-paper px-4 py-2.5 text-[14px] font-[510] text-void disabled:cursor-not-allowed disabled:opacity-45">
                Ask
              </button>
            </div>
            {formError && (
              <p className="mt-2 text-[13px] text-fog" role="alert">
                {formError}
              </p>
            )}
          </form>
        )}
        <p className="mb-3 text-[12px] text-ash">{live ? "Or replay one of six saved runs from the 51-question development set" : "Ask one of six questions from the 51 development set"}</p>
        <ul className="flex flex-wrap gap-2">
          {runs.map((r) => (
            <li key={r.id}>
              <button
                type="button"
                onClick={() => replay(r)}
                disabled={running}
                className="max-w-[420px] rounded-full bg-white/5 px-3.5 py-2 text-left text-[13px] leading-snug text-mist shadow-[inset_0_0_0_1px_var(--color-graphite)] transition-colors hover:bg-white/10 hover:text-paper disabled:cursor-not-allowed disabled:opacity-45"
              >
                <span className="text-ash">{r.company}: </span>
                {r.question.length > 78 ? `${r.question.slice(0, 77)}…` : r.question}
              </button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
