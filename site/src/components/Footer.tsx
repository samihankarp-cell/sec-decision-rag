export default function Footer() {
  return (
    <footer className="mx-auto max-w-[1200px] px-6 pt-8 pb-14">
      <div className="rule" />
      <div className="mt-8 flex flex-wrap items-start justify-between gap-6 text-[13px] text-ash">
        <p className="max-w-[56ch] leading-relaxed">
          Built by Samihan Karpe. Questions and filings come from FinanceBench (Patronus AI, CC-BY-NC-4.0). Not financial advice.
        </p>
        <nav aria-label="Elsewhere" className="flex gap-5 text-mist">
          <a href="https://github.com/samihankarp-cell" target="_blank" rel="noreferrer" className="underline decoration-smoke hover:decoration-mist">GitHub</a>
          <a href="https://www.linkedin.com/in/samihan-karpe-705604249/" target="_blank" rel="noreferrer" className="underline decoration-smoke hover:decoration-mist">LinkedIn</a>
        </nav>
      </div>
    </footer>
  );
}
