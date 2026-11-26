"use client";

import { useEffect, useRef, useState } from "react";
import { runs, type Run } from "@/data/runs";
import AnswerView from "./AnswerView";
import StepView from "./StepView";

type Turn = { n: number; run: Run };

/** Real time each step took, compressed so a 45 second run replays in about eight. */
const pace = (ms: number) => Math.min(1500, Math.max(520, ms / 14));

/** A chat that replays recorded runs of the agent: its real searches, probabilities and answers. */
export default function Chat() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [shown, setShown] = useState(0);
  const [done, setDone] = useState(true);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const counter = useRef(0);

  const current = turns[turns.length - 1];
  const running = !!current && !done;

  useEffect(() => () => void (timer.current && clearTimeout(timer.current)), []);

  useEffect(() => {
    scroller.current?.scrollTo({ top: scroller.current.scrollHeight, behavior: "smooth" });
  }, [shown, done, turns.length]);

  function ask(run: Run) {
    if (running) return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    counter.current += 1;
    setTurns((t) => [...t, { n: counter.current, run }]);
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

  function clear() {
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
          <span className="rounded bg-white/5 px-2 py-0.5 text-[12px] text-fog">Recorded runs</span>
        </div>
        <button type="button" onClick={clear} disabled={turns.length === 0} className="text-[13px] text-mist underline decoration-smoke underline-offset-4 hover:decoration-mist disabled:cursor-not-allowed disabled:opacity-40 disabled:no-underline">
          Clear
        </button>
      </div>

      <div ref={scroller} className="max-h-[620px] min-h-[300px] overflow-y-auto px-5 py-6" aria-live="polite">
        {turns.length === 0 && (
          <div className="mx-auto flex max-w-[52ch] flex-col items-center py-10 text-center">
            <p className="text-[17px] font-[510] text-paper">Pick a question below.</p>
            <p className="mt-2 text-[14px] leading-relaxed text-fog">
              Each one replays a real run of the agent on a FinanceBench question: what it searched for, the probability at every gate, and its answer or its refusal.
            </p>
          </div>
        )}

        <ol className="flex flex-col gap-8">
          {turns.map((t, idx) => {
            const last = idx === turns.length - 1;
            const stepsShown = last ? shown : t.run.steps.length;
            const finished = last ? done : true;
            return (
              <li key={t.n} className="flex flex-col gap-5">
                <div className="rise ml-auto max-w-[85%] rounded-xl bg-obsidian px-4 py-3 text-[15px] leading-snug text-paper shadow-[inset_0_0_0_1px_var(--color-graphite)]">
                  <p className="mb-1 font-mono text-[11px] text-ash">{t.run.company}</p>
                  {t.run.question}
                </div>
                <div className="max-w-[760px]">
                  <ol className="flex flex-col" aria-label="What the agent did">
                    {t.run.steps.slice(0, stepsShown).map((s, i) => (
                      <StepView key={i} step={s} />
                    ))}
                    {!finished && (
                      <li className="flex items-center gap-3 text-[13px] text-ash" aria-hidden>
                        <span className="h-2 w-2 animate-pulse rounded-full bg-fog motion-reduce:animate-none" />
                        Working…
                      </li>
                    )}
                  </ol>
                  {finished && <AnswerView run={t.run} />}
                </div>
              </li>
            );
          })}
        </ol>
      </div>

      <div className="border-t border-graphite px-5 py-4">
        <p className="mb-3 text-[12px] text-ash">Ask one of six questions from the 51 development set</p>
        <ul className="flex flex-wrap gap-2">
          {runs.map((r) => (
            <li key={r.id}>
              <button
                type="button"
                onClick={() => ask(r)}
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
