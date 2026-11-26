import { findings } from "@/data/results";

export default function Findings() {
  return (
    <section id="findings" className="mx-auto max-w-[1200px] scroll-mt-20 px-6 py-24" aria-labelledby="findings-h">
      <h2 id="findings-h" className="h-display text-[clamp(34px,5vw,48px)]">What we found</h2>
      <p className="mt-5 max-w-[60ch] text-[16px] text-fog">
        Things that surprised us along the way, kept as a dated log. Each one changed a decision.
      </p>
      <ul className="mt-12 divide-y divide-graphite border-y border-graphite">
        {findings.map((f) => (
          <li key={f.title} className="grid gap-x-8 gap-y-3 py-7 md:grid-cols-[120px_1fr_150px]">
            <time dateTime={f.date} className="font-mono text-[12px] text-ash md:pt-1">{f.date}</time>
            <div>
              <h3 className="text-[18px] font-[510] tracking-[-0.012em] text-paper">{f.title}</h3>
              <p className="mt-2 max-w-[64ch] text-[15px] leading-[1.6] text-fog">{f.takeaway}</p>
            </div>
            <p className="md:text-right">
              <span className="tabular inline-block rounded bg-white/5 px-2 py-1 font-mono text-[12px] text-mist">{f.badge}</span>
            </p>
          </li>
        ))}
      </ul>
    </section>
  );
}
