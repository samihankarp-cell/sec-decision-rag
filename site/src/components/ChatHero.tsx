import Chat from "./chat/Chat";
import { runSource } from "@/data/runs";

/** The top of the page: the agent itself. Everything that explains it sits below, in scroll order. */
export default function ChatHero() {
  return (
    <section id="top" className="mx-auto max-w-[1200px] px-6 pt-28 pb-16 sm:pt-32">
      <div className="max-w-[760px]">
        <h1 className="h-display rise text-[clamp(38px,6vw,64px)] text-balance">Ask an agent about an SEC filing.</h1>
        <p className="rise mt-6 max-w-[58ch] text-[17px] leading-[1.6] text-fog" style={{ ["--d" as string]: "80ms" }}>
          Every answer comes with the pages it read and the decision it made at each gate. When the evidence is not good enough, it says so instead of guessing.
        </p>
        <div className="rise mt-7 flex flex-wrap items-center gap-x-7 gap-y-4" style={{ ["--d" as string]: "160ms" }}>
          <a href="#results" className="rounded-md bg-lime px-4 py-2.5 text-[14px] font-[510] tracking-[-0.011em] text-void transition-transform hover:-translate-y-px">
            See the results
          </a>
          <a href="#pipeline" className="group inline-flex items-center gap-2 text-[14px] text-mist underline decoration-smoke underline-offset-4 hover:decoration-mist">
            How it works
            <span aria-hidden className="transition-transform group-hover:translate-x-0.5">→</span>
          </a>
        </div>
      </div>

      <p className="rise mt-10 max-w-[78ch] rounded-lg px-4 py-3 text-[13px] leading-relaxed text-fog shadow-[inset_0_0_0_1px_var(--color-graphite)]" style={{ ["--d" as string]: "220ms" }}>
        <span className="mr-2 rounded bg-white/5 px-2 py-0.5 text-[12px] font-[510] text-mist">Recorded</span>
        These are real runs of the agent on six FinanceBench development questions, replayed with their true searches, probabilities and answers. Typing your own question needs the agent deployed live, which is the next step. Run: <span className="font-mono text-ash">{runSource}</span>.
      </p>

      <div className="rise mt-5" style={{ ["--d" as string]: "280ms" }}>
        <Chat />
      </div>
    </section>
  );
}
