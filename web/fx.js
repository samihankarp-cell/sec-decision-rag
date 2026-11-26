// Ambient background (dot grid with signals) and scroll reveals for the info sections.

export function startBackground(canvas, host) {
  const ctx = canvas.getContext("2d");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const GAP = 28;
  let w = 0, h = 0, dpr = 1, mouse = { x: -999, y: -999 }, signals = [], visible = true;

  function size() {
    dpr = Math.min(2, devicePixelRatio || 1);
    w = host.clientWidth; h = host.clientHeight;
    canvas.width = w * dpr; canvas.height = h * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  function spawn() {
    const horiz = Math.random() < .5;
    const lane = Math.floor(Math.random() * ((horiz ? h : w) / GAP)) * GAP;
    signals.push({ horiz, lane, p: -60, speed: 1.2 + Math.random() * 1.6, len: 50 + Math.random() * 60 });
  }
  function frame() {
    if (visible) {
      ctx.clearRect(0, 0, w, h);
      for (let x = GAP / 2; x < w; x += GAP) for (let y = GAP / 2; y < h; y += GAP) {
        const d = Math.hypot(x - mouse.x, y - mouse.y);
        const a = .07 + Math.max(0, 1 - d / 160) * .3;
        ctx.fillStyle = d < 160 ? `rgba(228,242,34,${a * .8})` : `rgba(208,214,224,${a})`;
        ctx.fillRect(x - .75, y - .75, 1.5, 1.5);
      }
      for (const s of signals) {
        s.p += s.speed;
        const g = s.horiz ? ctx.createLinearGradient(s.p - s.len, 0, s.p, 0) : ctx.createLinearGradient(0, s.p - s.len, 0, s.p);
        g.addColorStop(0, "rgba(228,242,34,0)"); g.addColorStop(1, "rgba(228,242,34,.35)");
        ctx.strokeStyle = g; ctx.lineWidth = 1; ctx.beginPath();
        const L = s.lane + GAP / 2;
        if (s.horiz) { ctx.moveTo(s.p - s.len, L); ctx.lineTo(s.p, L); } else { ctx.moveTo(L, s.p - s.len); ctx.lineTo(L, s.p); }
        ctx.stroke();
      }
      signals = signals.filter((s) => s.p - s.len < (s.horiz ? w : h));
      if (signals.length < 5 && Math.random() < .02) spawn();
    }
    if (!reduced) requestAnimationFrame(frame);
  }
  size();
  addEventListener("resize", size);
  new ResizeObserver(size).observe(host);
  host.addEventListener("pointermove", (e) => { const r = host.getBoundingClientRect(); mouse = { x: e.clientX - r.left, y: e.clientY - r.top }; });
  host.addEventListener("pointerleave", () => (mouse = { x: -999, y: -999 }));
  new IntersectionObserver(([en]) => (visible = en.isIntersecting)).observe(host);
  frame();
}

export function startScrollFx() {
  gsap.registerPlugin(ScrollTrigger);
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) {
    document.querySelectorAll("[data-count]").forEach(setFinal);
    return;
  }
  ScrollTrigger.batch(".reveal", {
    start: "top 88%", once: true,
    onEnter: (els) => gsap.to(els, { opacity: 1, y: 0, duration: .8, stagger: .08, ease: "power3.out" }),
  });
  gsap.to(".steps4 .rail", { scaleX: 1, ease: "none", scrollTrigger: { trigger: ".steps4", start: "top 85%", end: "bottom 60%", scrub: .6 } });
  document.querySelectorAll("[data-count]").forEach((elt) => {
    const n = { v: 0 }, to = parseFloat(elt.dataset.count), dec = +(elt.dataset.dec || 0), suf = elt.dataset.suffix || "";
    gsap.to(n, { v: to, duration: 1.6, ease: "power2.out", scrollTrigger: { trigger: elt, start: "top 90%", once: true },
      onUpdate: () => (elt.textContent = n.v.toLocaleString(undefined, { minimumFractionDigits: dec, maximumFractionDigits: dec }) + suf) });
  });
}

function setFinal(elt) {
  const dec = +(elt.dataset.dec || 0);
  elt.textContent = parseFloat(elt.dataset.count).toLocaleString(undefined, { minimumFractionDigits: dec, maximumFractionDigits: dec }) + (elt.dataset.suffix || "");
}
