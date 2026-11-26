import { frozen } from "@/data/results";

const ROWS = [
  { id: "GATE", what: "Is the evidence enough to answer?", rule: `at least ${frozen.enoughThreshold}`, proof: "AUROC 0.94 on dev; wrongly says enough on 2 of 51" },
  { id: "WIDEN", what: "Not enough: look further down the ranking", rule: `${frozen.widenBy} pages at a time, to rank ${frozen.maxRank}`, proof: "before any new search is tried" },
  { id: "DROP", what: "Throw a page out", rule: `below ${frozen.dropBelow}`, proof: "0 of 75 gold pages lost on dev" },
  { id: "WRITE", what: "Pages the writer reads, best first", rule: `at most ${frozen.writerCap}`, proof: "arithmetic goes through a calculator tool" },
  { id: "CHECK", what: "Is every claim in the answer supported?", rule: `at least ${frozen.factThreshold}`, proof: "threshold swept from 0.3 to 0.7 on dev" },
];

/** The thresholds the agent runs with, frozen on the development questions before the test set was opened. */
export default function FrozenConfig() {
  return (
    <figure className="card mt-6 overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-graphite px-6 py-3.5">
        <figcaption className="font-mono text-[12px] text-fog">config/frozen.yaml</figcaption>
        <span className="text-[12px] text-ash">Locked on the dev questions before the test set was opened</span>
      </div>
      <ul className="divide-y divide-graphite">
        {ROWS.map((r) => (
          <li key={r.id} className="grid gap-x-6 gap-y-1 px-6 py-4 md:grid-cols-[72px_1.4fr_1fr_1.3fr] md:items-baseline">
            <span className="font-mono text-[12px] text-ash">{r.id}</span>
            <span className="text-[15px] font-[510] text-paper">{r.what}</span>
            <span className="font-mono text-[13px] text-mist">{r.rule}</span>
            <span className="text-[13px] text-fog">{r.proof}</span>
          </li>
        ))}
      </ul>
      <div className="border-t border-graphite px-6 py-3.5 font-mono text-[12px] text-ash">
        Gates and checks: Gemini Decisions API, $0.10 per million input tokens, a yes/no probability per question
      </div>
    </figure>
  );
}
