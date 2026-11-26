const LINKS = [
  { href: "#results", label: "Results" },
  { href: "#pipeline", label: "How it works" },
  { href: "#findings", label: "Findings" },
  { href: "#method", label: "Method" },
];

/** A thin top bar: wordmark left, plain-text links, one white pill on the right. */
export default function Nav() {
  return (
    <header className="fixed inset-x-0 top-0 z-50 border-b border-graphite/70 bg-void/80 backdrop-blur-md">
      <div className="mx-auto flex h-14 max-w-[1200px] items-center justify-between px-6">
        <a href="#top" className="flex items-center gap-2.5 text-[16px] font-[510] tracking-[-0.011em] text-paper" aria-label="Decision-Gated RAG, back to the top">
          <svg width="18" height="18" viewBox="0 0 18 18" fill="none" aria-hidden>
            <rect x="1" y="1" width="16" height="16" rx="4" stroke="currentColor" strokeWidth="1.4" />
            <path d="M5 9h8" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
            <path d="M9 5v8" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" opacity="0.4" />
          </svg>
          Decision-Gated RAG
        </a>
        <nav aria-label="Sections" className="hidden items-center gap-1 md:flex">
          {LINKS.map((l) => (
            <a key={l.href} href={l.href} className="rounded-md px-3 py-2 text-[13px] text-mist transition-colors hover:text-paper hover:underline">
              {l.label}
            </a>
          ))}
        </nav>
        <a href="#results" className="rounded-full bg-paper px-4 py-2 text-[13px] font-[510] text-void transition-opacity hover:opacity-90">
          See results
        </a>
      </div>
    </header>
  );
}
