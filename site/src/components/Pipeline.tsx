import { corpus, frozen } from "@/data/results";
import FrozenConfig from "./FrozenConfig";

const STEPS = [
  { n: "01", name: "Rewrite", text: "Turns the question into search terms. It may answer null for the company rather than guess one.", tag: frozen.models.rewriter },
  { n: "02", name: "Search", text: `Meaning search plus keyword search over ${corpus.pages.toLocaleString("en-US")} pages from ${corpus.filings} filings, merged by Reciprocal Rank Fusion. Top 50 pages.`, tag: "pgvector · Postgres full-text" },
  { n: "03", name: "Rerank", text: "Re-sorts the 50 pages by how well each fits the original question.", tag: frozen.models.reranker },
  { n: "04", name: "Gate", text: `One yes/no from Decisions: do the top five pages together answer it? Below ${frozen.enoughThreshold}, the agent widens by five pages at a time, to rank ${frozen.maxRank}, before trying a new search. Pages under ${frozen.dropBelow} are dropped.`, tag: "Decisions" },
  { n: "05", name: "Write", text: `Reads the kept pages, best first, at most ${frozen.writerCap}. Arithmetic goes through a calculator tool with a library of standard finance formulas, not the model's own sums.`, tag: frozen.models.writer },
  { n: "06", name: "Check", text: `Decisions checks that each claim is supported by the pages, at ${frozen.factThreshold} or higher. An unsupported answer is retried or turned into an honest abstention.`, tag: "Decisions" },
];

export default function Pipeline() {
  return (
    <section id="pipeline" className="mx-auto max-w-[1200px] scroll-mt-20 px-6 py-24" aria-labelledby="pipeline-h">
      <h2 id="pipeline-h" className="h-display text-[clamp(34px,5vw,48px)]">How it works</h2>
      <p className="mt-5 max-w-[60ch] text-[16px] text-fog">
        Six steps. The experiment swaps what makes the decisions in steps 3, 4 and 6, and measures accuracy, cost and speed for each choice.
      </p>
      <ol className="card mt-12 divide-y divide-graphite">
        {STEPS.map((s) => (
          <li key={s.n} className="grid gap-x-6 gap-y-2 px-6 py-5 md:grid-cols-[48px_150px_1fr_220px] md:items-baseline">
            <span className="font-mono text-[12px] text-ash">{s.n}</span>
            <h3 className="text-[16px] font-[510] text-paper">{s.name}</h3>
            <p className="max-w-[62ch] text-[15px] leading-[1.6] text-fog">{s.text}</p>
            <span className="font-mono text-[12px] text-mist md:text-right">{s.tag}</span>
          </li>
        ))}
      </ol>
      <FrozenConfig />
    </section>
  );
}
