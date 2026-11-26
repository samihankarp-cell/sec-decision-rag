import { dev, devQuestions, testRun, type DevConfig } from "@/data/results";

const usd = (n: number, digits = 4) => `$${n.toFixed(digits).replace(/0+$/, "").replace(/\.$/, "")}`;

/** A point estimate drawn as a tick inside its 95% interval, on a 0 to 100 scale. */
function Interval({ label, m }: { label: string; m: { value: number; lo: number; hi: number } }) {
  return (
    <div className="grid items-center gap-x-6 gap-y-2 py-5 md:grid-cols-[230px_1fr_150px]">
      <p className="text-[15px] text-paper">{label}</p>
      <div className="relative h-7" role="img" aria-label={`${m.value}%, 95% interval ${m.lo} to ${m.hi} percent`}>
        <div className="absolute inset-x-0 top-1/2 h-px bg-graphite" />
        {[0, 25, 50, 75, 100].map((t) => (
          <span key={t} className="absolute top-1/2 h-2 w-px -translate-y-1/2 bg-smoke" style={{ left: `${t}%` }} />
        ))}
        <div className="grow absolute top-1/2 h-[6px] -translate-y-1/2 rounded-full bg-smoke" style={{ left: `${m.lo}%`, width: `${m.hi - m.lo}%` }} />
        <div className="absolute top-1/2 h-[20px] w-[2px] -translate-y-1/2 rounded-full bg-paper" style={{ left: `${m.value}%` }} />
      </div>
      <p className="tabular text-[15px] text-paper md:text-right">
        {m.value}% <span className="text-[13px] text-ash">{m.lo} to {m.hi}</span>
      </p>
    </div>
  );
}

function Bar({ label, value, tone }: { label: string; value: number; tone: string }) {
  return (
    <div className="grid grid-cols-[104px_1fr_48px] items-center gap-3">
      <span className="text-[13px] text-fog">{label}</span>
      <div className="h-2 rounded-full bg-graphite" role="img" aria-label={`${label} ${value}%`}>
        <div className={`grow h-full rounded-full ${tone}`} style={{ width: `${value}%` }} />
      </div>
      <span className="tabular text-right text-[13px] text-mist">{value}%</span>
    </div>
  );
}

function DevBlock({ d }: { d: DevConfig }) {
  return (
    <li className="py-6">
      <div className="mb-4 flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
        <p className="flex items-center gap-3">
          <span className="font-mono text-[12px] text-ash">{d.id}</span>
          <span className="text-[15px] font-[510] text-paper">{d.name}</span>
          <span className="text-[13px] text-fog">{d.detail}</span>
          {d.gated && <span className="rounded bg-white/5 px-1.5 py-0.5 text-[11px] text-fog">gated</span>}
        </p>
        <p className="tabular font-mono text-[12px] text-ash">
          list {usd(d.listCostPerQuestion)} per question · billed {usd(d.billed, 3)} total
        </p>
      </div>
      <div className="flex flex-col gap-2.5">
        <Bar label="Accuracy" value={d.accuracy} tone="bg-paper" />
        <Bar label="When it answers" value={d.selective} tone="bg-fog" />
        <Bar label="Answered" value={Math.round((d.answered / devQuestions) * 1000) / 10} tone="bg-smoke" />
      </div>
    </li>
  );
}

export default function Results() {
  const stats = [
    { k: "Answered", v: testRun.answered },
    { k: "Abstained", v: `${testRun.abstained} (${testRun.abstainRate}%)` },
    { k: "Wrong", v: testRun.wrong },
    { k: "Cost per question", v: `${usd(testRun.listCostPerQuestion)} list` },
    { k: "Median latency", v: `${testRun.latency.p50}s` },
    { k: "Slowest 5%", v: `${testRun.latency.p95}s` },
  ];
  return (
    <section id="results" className="mx-auto max-w-[1200px] scroll-mt-20 px-6 py-24" aria-labelledby="results-h">
      <h2 id="results-h" className="h-display text-[clamp(34px,5vw,48px)]">Results</h2>
      <p className="mt-5 max-w-[60ch] text-[16px] text-fog">
        The question behind the project: can a decision-only model replace LLM calls inside an agent? Gating trades coverage for trust. The ungated setups answer every question and are right about half the time. The gated agent answers about half to two thirds, and is right far more often when it does.
      </p>

      <div className="card mt-12">
        <div className="flex flex-wrap items-center justify-between gap-3 px-6 pt-6">
          <h3 className="text-[15px] font-[510] text-paper">Locked test run</h3>
          <div className="flex flex-wrap gap-1.5 text-[12px] text-fog">
            {[`${testRun.questions} questions`, "run once", "nothing tuned", "D4, our agent"].map((t) => (
              <span key={t} className="rounded bg-white/5 px-2 py-1">{t}</span>
            ))}
          </div>
        </div>
        <div className="divide-y divide-graphite px-6">
          <Interval label={`Accuracy, all ${testRun.questions} questions`} m={testRun.accuracy} />
          <Interval label={`Accuracy when it answers (${testRun.answered})`} m={testRun.selective} />
        </div>
        <div className="flex justify-between px-6 pb-1 font-mono text-[11px] text-ash md:pl-[calc(24px+230px+24px)] md:pr-[calc(24px+150px+24px)]" aria-hidden>
          <span>0%</span><span>25</span><span>50</span><span>75</span><span>100%</span>
        </div>
        <p className="px-6 pt-3 text-[13px] text-ash">The tick is the result. The bar is the 95% bootstrap interval: with 99 questions the true score could plausibly sit anywhere inside it.</p>
        <dl className="mt-6 grid grid-cols-2 border-t border-graphite md:grid-cols-6">
          {stats.map((s, i) => (
            <div key={s.k} className={`px-6 py-4 ${i > 0 ? "md:border-l md:border-graphite" : ""}`}>
              <dt className="text-[12px] text-ash">{s.k}</dt>
              <dd className="tabular mt-1 text-[16px] font-[510] text-paper">{s.v}</dd>
            </div>
          ))}
        </dl>
      </div>

      <div className="card mt-6 px-6 pt-6 pb-2">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="text-[15px] font-[510] text-paper">Development comparison</h3>
          <div className="flex flex-wrap gap-1.5 text-[12px] text-fog">
            <span className="rounded bg-white/5 px-2 py-1">{devQuestions} dev questions</span>
            <span className="rounded bg-white/5 px-2 py-1">same questions, four setups</span>
          </div>
        </div>
        <ul className="mt-2 divide-y divide-graphite">
          {dev.map((d) => (
            <DevBlock key={d.id} d={d} />
          ))}
        </ul>
        <p className="border-t border-graphite py-4 text-[13px] leading-relaxed text-ash">
          These are the questions the thresholds were chosen on, so read them as development evidence, not a final score. A fifth setup, a general LLM as the judge, was started and cancelled after 2 of {devQuestions} questions.
        </p>
      </div>
    </section>
  );
}
