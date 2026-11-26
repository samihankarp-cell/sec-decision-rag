import type { Run } from "@/data/runs";

const usd = (n: number) => `$${n.toFixed(4).replace(/0+$/, "").replace(/\.$/, "")}`;

const VERDICT: Record<string, string> = {
  correct: "Graded correct",
  incorrect: "Graded incorrect",
  abstained: "Abstained, as it should when unsure",
};

/** The end of a run: the answer or the abstention, its sources, and an honest verdict. */
export default function AnswerView({ run }: { run: Run }) {
  const abstained = run.outcome === "abstained";
  return (
    <div className="rise mt-5 border-t border-graphite pt-5">
      <p className="font-mono text-[11px] tracking-wide text-ash uppercase">{abstained ? "Abstained" : "Answer"}</p>
      <p className="mt-2 max-w-[68ch] text-[17px] leading-[1.55] font-[510] tracking-[-0.011em] text-paper">{run.answer}</p>
      {abstained && run.reason && (
        <p className="mt-3 max-w-[68ch] text-[14px] leading-relaxed text-fog">
          <span className="text-mist">Why: </span>
          {run.reason}
        </p>
      )}

      {run.kept.length > 0 && (
        <div className="mt-4">
          <p className="font-mono text-[11px] tracking-wide text-ash uppercase">Pages it read</p>
          <ul className="mt-2 flex flex-wrap gap-1.5">
            {run.kept.map((k) => (
              <li key={`${k.doc}-${k.page}`} className="tabular rounded bg-white/5 px-2 py-1 font-mono text-[12px] text-mist">
                {k.doc} · p.{k.page} · {k.p.toFixed(2)}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="mt-5 flex flex-wrap items-center gap-x-5 gap-y-2 text-[12px] text-ash">
        {run.verdict && <span className="rounded-full bg-white/5 px-3 py-1 text-[12px] text-mist">{VERDICT[run.verdict]}</span>}
        <span className="tabular font-mono">{run.seconds}s</span>
        <span className="tabular font-mono">{usd(run.listCost)} at list price</span>
        <span className="tabular font-mono">{usd(run.billed)} billed</span>
      </div>

      {run.reference && (
        <details className="group mt-4 text-[13px]">
          <summary className="inline-flex cursor-pointer list-none items-center gap-2 text-mist underline decoration-smoke underline-offset-4 hover:decoration-mist">
            Compare with the benchmark&apos;s reference answer
          </summary>
          <div className="mt-3 max-w-[68ch] leading-relaxed text-fog">
            <p><span className="text-mist">Reference: </span>{run.reference}</p>
            {run.verdictReason && <p className="mt-2"><span className="text-mist">Grader: </span>{run.verdictReason}</p>}
          </div>
        </details>
      )}
    </div>
  );
}
