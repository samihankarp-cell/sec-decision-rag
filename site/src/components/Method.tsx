import { corpus, grader, testRun } from "@/data/results";

const ITEMS = [
  { k: "Data", v: `The FinanceBench open sample from Patronus AI: ${corpus.questions} questions over ${corpus.filings} SEC filings. Licensed CC-BY-NC-4.0, used here for a non-commercial portfolio project.` },
  { k: "Split", v: `${corpus.dev} development questions and ${corpus.test} locked test questions. Every prompt, threshold and model was chosen on the development split. The test file was checksum-verified, then run once with settings as built.` },
  { k: "Grading", v: `Answers were graded by ${grader.chosen.name}, chosen by hand-labelling 30 answers: it agreed with the owner on ${grader.chosen.agreed} of ${grader.chosen.of} (kappa ${grader.chosen.kappa}), ahead of ${grader.runnerUp.name} at ${grader.runnerUp.agreed} of ${grader.runnerUp.of}.` },
  { k: "Uncertainty", v: `Intervals are 95% bootstrap intervals. With ${testRun.questions} questions they are wide: accuracy-when-answering spans ${testRun.selective.lo} to ${testRun.selective.hi}%. Read the result as "about three in four", not as a precise 75.7.` },
  { k: "Limits", v: "Only our own agent was run on the test set. The ungated and Decisions-ranked setups were compared on development questions only. Latency was measured on two parallel workers using free-tier endpoints, so it is not production speed." },
];

export default function Method() {
  return (
    <section id="method" className="mx-auto max-w-[1200px] scroll-mt-20 px-6 py-24" aria-labelledby="method-h">
      <h2 id="method-h" className="h-display text-[clamp(34px,5vw,48px)]">Method and limits</h2>
      <p className="mt-5 max-w-[60ch] text-[16px] text-fog">How to read the numbers, and what they do not show.</p>
      <dl className="card mt-12 divide-y divide-graphite">
        {ITEMS.map((i) => (
          <div key={i.k} className="grid gap-x-6 gap-y-2 px-6 py-5 md:grid-cols-[150px_1fr]">
            <dt className="text-[15px] font-[510] text-paper">{i.k}</dt>
            <dd className="max-w-[72ch] text-[15px] leading-[1.6] text-fog">{i.v}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
