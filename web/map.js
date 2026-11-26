// Live agent map: SVG nodes + edges that mirror the LangGraph in agent.py.
const NS = "http://www.w3.org/2000/svg";
const W = 104, H = 38;

export const NODES = {
  q:        { x: 70,  y: 70,  t: "Question" },
  rewrite:  { x: 215, y: 70,  t: "Rewrite" },
  search:   { x: 360, y: 70,  t: "Search + rerank" },
  gate:     { x: 520, y: 70,  t: "Evidence gate" },
  fallback: { x: 700, y: 70,  t: "Fallback" },
  write:    { x: 520, y: 200, t: "Write + calc" },
  check:    { x: 360, y: 200, t: "Fact check" },
  answer:   { x: 170, y: 160, t: "Answer" },
  abstain:  { x: 170, y: 250, t: "Abstain" },
};

const EDGES = {
  "q-rewrite":       ["M122,70 H163"],
  "rewrite-search":  ["M267,70 H308"],
  "search-gate":     ["M412,70 H468"],
  "gate-search":     ["M520,51 C520,4 360,4 360,51", "retry", 440, 18, true],
  "gate-fallback":   ["M572,70 H648"],
  "gate-write":      ["M520,89 V181"],
  "fallback-write":  ["M700,89 C700,170 650,200 572,200"],
  "write-check":     ["M468,200 H412"],
  "check-write":     ["M360,219 C360,292 520,292 520,219", "redo", 440, 300, true],
  "check-answer":    ["M308,200 C262,200 262,160 222,160"],
  "check-abstain":   ["M308,200 C262,200 262,250 222,250"],
  "fallback-abstain":["M752,70 C792,70 792,318 420,318 C280,318 262,262 222,254", "nothing found", 600, 312, true],
};

let svg, nodes = {}, paths = {}, layer;

const el = (tag, attrs = {}, parent) => {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
};

export function buildMap(root) {
  svg = root;
  const edges = el("g", {}, svg);
  for (const [key, [d, label, lx, ly, dash]] of Object.entries(EDGES)) {
    paths[key] = el("path", { d, class: `edge${dash ? " dash" : ""}` }, edges);
    if (label) el("text", { x: lx, y: ly, class: "label", "text-anchor": "middle" }, edges).textContent = label;
  }
  layer = el("g", {}, svg);                       // hot edges + pulses
  const ng = el("g", {}, svg);
  for (const [id, n] of Object.entries(NODES)) {
    const g = el("g", { class: "node", transform: `translate(${n.x - W / 2},${n.y - H / 2})` }, ng);
    el("rect", { class: "halo", x: -4, y: -4, width: W + 8, height: H + 8, rx: 10 }, g);
    el("rect", { width: W, height: H, rx: 7 }, g);
    el("text", { x: W / 2, y: H / 2 + 4.5, class: "t", "text-anchor": "middle" }, g).textContent = n.t;
    el("text", { x: W / 2, y: H + 16, class: "v", "text-anchor": "middle" }, g);
    nodes[id] = g;
  }
}

export function resetMap() {
  layer.innerHTML = "";
  for (const g of Object.values(nodes)) { g.setAttribute("class", "node"); g.querySelector(".v").textContent = ""; }
}

export function setNode(id, state) {
  const g = nodes[id];
  g.classList.remove("active");
  if (state) g.classList.add(state);
  if (state === "active") {
    const halo = g.querySelector(".halo");
    gsap.fromTo(halo, { opacity: .9, scale: 1, transformOrigin: "50% 50%" },
      { opacity: 0, scale: 1.18, duration: .9, ease: "power2.out" });
  }
}

export function setValue(id, text) {
  const v = nodes[id].querySelector(".v");
  v.textContent = text;
  gsap.fromTo(v, { opacity: 0, y: -4 }, { opacity: 1, y: 0, duration: .3 });
}

export function finishNode(id) { nodes[id].classList.remove("active"); nodes[id].classList.add("done"); }

/* ---------- replay a run on the map ---------- */
const TARGET = { rewrite: "rewrite", rerank: "search", gate: "gate", retry_query: "search", fallback: "fallback",
  write: "write", fact_check: "check", answer: "answer", abstain: "abstain" };
let token = 0;
const pause = (s) => new Promise((r) => gsap.delayedCall(s, r));

export async function playRun(run, m) {
  const mine = ++token;
  const live = () => mine === token;
  resetMap();
  const meter = { time: 0, calls: 0, cost: 0 };
  const draw = () => { m.time.textContent = `${(meter.time / 1000).toFixed(1)}s`; m.calls.textContent = meter.calls; m.cost.textContent = `$${meter.cost.toFixed(4)}`; };
  draw();
  setNode("q", "done");
  let prev = "q";
  for (const [i, e] of run.trace.entries()) {
    if (!live()) return;
    const to = TARGET[e.node] || "abstain";
    await travel(`${prev}-${to}`, .6);
    if (!live()) return;
    if (prev !== to) finishNode(prev);
    setNode(to, "active");
    if (e.model) meter.calls += 1;
    gsap.to(meter, { time: meter.time + (e.ms || 0), cost: meter.cost + (e.cost || 0), duration: .6, ease: "none", onUpdate: draw });
    if (e.node === "rewrite") setValue("rewrite", e.model);
    if (e.node === "rerank") setValue("search", "50 → reranked");
    if (e.node === "retry_query") setValue("search", "new query");
    if (e.node === "gate") for (const rd of e.rounds || []) {
      setNode("gate", "active");
      setValue("gate", `round ${rd.round} · ${rd.enough.toFixed(2)}${rd.enough >= .7 ? " ✓" : ""}`);
      await pause(.5);
    }
    if (e.node === "fallback") setValue("fallback", e.detail?.match(/best [\d.]+/)?.[0] || "checking");
    if (e.node === "write") setValue("write", e.calc ? `${e.calc.id} = ${e.calc.value}` : prev === "check" ? "redraft" : "drafting");
    if (e.node === "fact_check") {
      const failed = run.trace[i + 1] && ["write", "abstain"].includes(run.trace[i + 1].node);
      setValue("check", failed ? "contradiction" : "passed");
      if (failed) setNode("check", "fail");
    }
    if (e.node === "answer") setNode("answer", "ok");
    if (e.node === "abstain") setNode("abstain", "fail");
    await pause(.55);
    prev = to;
  }
}

/** Send a lime pulse along an edge; resolves when it arrives. */
export function travel(key, duration = .7) {
  const base = paths[key];
  if (!base) return Promise.resolve();
  const len = base.getTotalLength();
  const hot = el("path", { d: base.getAttribute("d"), class: "edge-hot" }, layer);
  hot.style.strokeDasharray = len; hot.style.strokeDashoffset = len;
  const dot = el("circle", { r: 4, class: "pulse" }, layer);
  const p = { t: 0 };
  return new Promise((resolve) => {
    gsap.to(p, {
      t: 1, duration, ease: "power1.inOut",
      onUpdate() {
        const pt = base.getPointAtLength(p.t * len);
        dot.setAttribute("cx", pt.x); dot.setAttribute("cy", pt.y);
        hot.style.strokeDashoffset = len * (1 - p.t);
      },
      onComplete() {
        gsap.to(dot, { attr: { r: 9 }, opacity: 0, duration: .35, onComplete: () => dot.remove() });
        gsap.to(hot, { opacity: .45, duration: .8, delay: .2 });
        resolve();
      },
    });
  });
}
