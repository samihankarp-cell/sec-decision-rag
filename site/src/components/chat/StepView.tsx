import { frozen } from "@/data/results";
import type { Step } from "@/data/runs";

const label = "font-mono text-[11px] tracking-wide text-ash uppercase";

function Dot({ tone = "idle" }: { tone?: "idle" | "ok" | "stop" }) {
  const ring = tone === "stop" ? "border-paper bg-paper" : tone === "ok" ? "border-mist bg-mist" : "border-smoke bg-void";
  return <span className={`mt-[7px] block h-2 w-2 shrink-0 rounded-full border ${ring}`} aria-hidden />;
}

const money = (v: number) => (Number.isInteger(v) ? v.toLocaleString("en-US") : v.toLocaleString("en-US", { maximumFractionDigits: 2 }));

/** One step of a recorded run, in plain words, with the real numbers the agent saw. */
export default function StepView({ step }: { step: Step }) {
  switch (step.kind) {
    case "rewrite":
      return (
        <Row tone="ok" tag="Rewrite">
          <p className="text-[14px] text-mist">
            Searching for <span className="text-paper">“{step.query}”</span>
          </p>
          <Chips items={[step.company ? `company: ${step.company}` : "company: none", step.fiscalYear && step.fiscalYear !== "None" ? `year: ${step.fiscalYear}` : "year: none"]} />
        </Row>
      );
    case "search":
      return (
        <Row tone="ok" tag="Search">
          <p className="text-[14px] text-mist">Searched the filings, kept the {step.pages} best pages and reranked them.</p>
        </Row>
      );
    case "gate": {
      const enough = step.enough >= frozen.enoughThreshold;
      return (
        <Row tone={enough ? "ok" : "idle"} tag={`Gate · round ${step.round}`}>
          <p className="text-[14px] text-mist">
            Do these {step.scores.length} pages answer the question? Decisions says <span className="tabular text-paper">{step.enough.toFixed(2)}</span>
            {enough ? ", enough" : ", not enough yet"} <span className="text-ash">(needs {frozen.enoughThreshold})</span>.
          </p>
          <ul className="mt-2 flex flex-wrap gap-1.5">
            {step.scores.map((s) => {
              const out = step.dropped.includes(s.label);
              return (
                <li key={s.label} className={`tabular rounded px-2 py-0.5 font-mono text-[12px] ${out ? "bg-white/[0.03] text-ash line-through" : "bg-white/5 text-mist"}`}>
                  {s.label} {s.p.toFixed(2)}
                  {out ? " dropped" : ""}
                </li>
              );
            })}
          </ul>
        </Row>
      );
    }
    case "write":
      return (
        <Row tone="ok" tag={step.attempt > 1 ? `Write · attempt ${step.attempt}` : "Write"}>
          <p className="text-[14px] text-mist">{step.attempt > 1 ? "Trying again with the checker's complaint in mind." : "Reading the kept pages and drafting an answer."}</p>
          {step.tools.map((t, i) => (
            <p key={i} className="mt-2 font-mono text-[12px] leading-relaxed text-fog">
              calculator · {t.formula} <span className="text-ash">with</span> {Object.entries(t.inputs).map(([k, v]) => `${k} = ${money(v)}`).join(", ")}{" "}
              <span className="text-ash">=</span> <span className="text-paper">{t.value !== null ? money(t.value) : "?"}{t.unit === "%" ? "%" : ""}</span>
            </p>
          ))}
          {step.facts.length > 0 && (
            <ul className="mt-2 flex flex-col gap-1">
              {step.facts.slice(0, 3).map((f, i) => (
                <li key={i} className="text-[13px] leading-snug text-fog">
                  <span className="font-mono text-[11px] text-ash">{f.page}</span> “{f.quote}”
                </li>
              ))}
            </ul>
          )}
        </Row>
      );
    case "check": {
      const failed = step.failed.length > 0;
      return (
        <Row tone={failed ? "stop" : "ok"} tag="Check">
          <p className="text-[14px] text-mist">
            {failed ? (
              <>The answer did not pass. </>
            ) : (
              <>Every claim is supported. </>
            )}
            {step.lowestSupport !== null && (
              <>
                Weakest claim scored <span className="tabular text-paper">{step.lowestSupport.toFixed(2)}</span> <span className="text-ash">(needs {frozen.factThreshold})</span>
                {step.contradiction !== null && (
                  <>
                    ; contradiction risk <span className="tabular text-paper">{step.contradiction.toFixed(2)}</span>
                  </>
                )}
                .
              </>
            )}
          </p>
          {failed && (
            <ul className="mt-2 flex flex-col gap-1">
              {step.failed.map((f, i) => (
                <li key={i} className="text-[13px] leading-snug text-fog">{f}</li>
              ))}
            </ul>
          )}
        </Row>
      );
    }
  }
}

function Row({ tag, tone, children }: { tag: string; tone: "idle" | "ok" | "stop"; children: React.ReactNode }) {
  return (
    <li className="rise relative flex gap-3 pb-4 before:absolute before:top-5 before:bottom-0 before:left-[3.5px] before:w-px before:bg-graphite last:before:hidden">
      <Dot tone={tone} />
      <div className="min-w-0 pb-1">
        <p className={label}>{tag}</p>
        <div className="mt-1">{children}</div>
      </div>
    </li>
  );
}

function Chips({ items }: { items: string[] }) {
  return (
    <p className="mt-1.5 flex flex-wrap gap-1.5">
      {items.map((t) => (
        <span key={t} className="rounded bg-white/5 px-2 py-0.5 font-mono text-[12px] text-fog">{t}</span>
      ))}
    </p>
  );
}
