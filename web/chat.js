// Chat thread: user bubble, live "thinking" ticker, sources, streamed answer.
import { ask, isDemo } from "./api.js";

const $ = (s, r = document) => r.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
const K = reduced ? 0.01 : 1;
const wait = (s) => new Promise((r) => gsap.delayedCall(s * K, r));
const MARK = () => document.getElementById("mark-tpl").innerHTML;

const NAME = { rewrite: "Rewrite", rerank: "Search + rerank", gate: "Evidence gate", retry_query: "Retry search",
  fallback: "Page-by-page fallback", write: "Write + calculate", fact_check: "Fact check", answer: "Answer", abstain: "Abstain" };

function label(e, next) {
  switch (e.node) {
    case "rewrite": return "Reading the question";
    case "rerank": return "Searching filings · 50 candidates";
    case "retry_query": return "Not enough yet · trying a new search";
    case "fallback": return "Checking pages one by one";
    case "write": return e.calc ? "Calculating with Python" : "Writing the answer";
    case "fact_check": return next && ["write", "abstain"].includes(next.node) ? "Fact check found a problem" : "Fact-checking every claim";
    default: return null;
  }
}

const thread = () => $("#thread");
const scrollDown = () => thread().scrollTo({ top: thread().scrollHeight, behavior: reduced ? "auto" : "smooth" });

function setLabel(tick, text) {
  const lab = $(".lab", tick), old = $("span", lab), nu = document.createElement("span");
  nu.textContent = text; lab.appendChild(nu);
  gsap.fromTo(nu, { yPercent: 100, opacity: 0 }, { yPercent: 0, opacity: 1, duration: .35 * K, ease: "power3.out" });
  if (old) gsap.to(old, { yPercent: -100, opacity: 0, duration: .35 * K, ease: "power3.out", onComplete: () => old.remove() });
  lab.style.minWidth = `${Math.max(180, text.length * 7.4)}px`;
}

function sourcesHTML(pages) {
  return pages.map((p) => `<div class="src" data-p="${p.label}" style="position:relative">
    <div class="top"><span class="lbl mono">${p.label}</span><span>p.${p.page}</span><span class="mono" style="margin-left:auto" data-score>—</span></div>
    <div class="doc" title="${esc(p.doc)}">${esc(p.doc)}</div><div class="bar"><i></i></div><span class="scan"></span></div>`).join("");
}

async function revealSources(box, pages) {
  box.innerHTML = sourcesHTML(pages);
  const cards = [...box.children];
  gsap.from(cards, { y: 10, opacity: 0, duration: .45 * K, stagger: .07 * K, ease: "power3.out" });
  cards.forEach((c, i) => {
    const p = pages[i], n = { v: 0 }, tl = gsap.timeline({ delay: (.15 + i * .1) * K });
    tl.to($(".scan", c), { opacity: 1, duration: .2 * K }).to($(".scan", c), { opacity: 0, duration: .5 * K })
      .to($(".bar i", c), { width: `${p.score * 100}%`, duration: .6 * K, ease: "power3.out" }, .1 * K)
      .to(n, { v: p.score, duration: .6 * K, onUpdate: () => ($("[data-score]", c).textContent = n.v.toFixed(2)) }, .1 * K);
    if (p.status === "dropped") tl.add(() => c.classList.add("dropped"));
  });
  await wait(.6 + pages.length * .1);
}

function answerHTML(text) {
  return text.split(/(\[P\d+\])/).map((part) => {
    const m = part.match(/^\[(P\d+)\]$/);
    if (m) return `<span class="w"><button class="cite" data-p="${m[1]}">${m[1]}</button></span>`;
    return part.split(/(\s+)/).map((w) => (w ? `<span class="w">${esc(w)}</span>` : "")).join("");
  }).join("");
}

export async function sendMessage(question, decider, onDone) {
  $("#empty")?.remove();
  const msgs = $("#msgs");
  const user = document.createElement("div");
  user.className = "msg-user"; user.textContent = question; msgs.appendChild(user);
  gsap.from(user, { y: 12, opacity: 0, duration: .4 * K, ease: "power3.out" });

  const ai = document.createElement("div");
  ai.className = "msg-ai";
  ai.innerHTML = `<div class="av">${MARK()}</div><div class="body">
    <button class="think" type="button" aria-expanded="false"><span class="spin"></span><span class="lab"></span><span class="time mono">0.0s</span></button>
    <ol class="trace"></ol><div class="sources"></div><div class="answer"></div><div class="extra"></div>
    <div class="actions"><button class="act" data-act="copy" type="button">Copy</button><button class="act" data-act="map" type="button">See it on the agent graph ↓</button></div></div>`;
  msgs.appendChild(ai);
  gsap.from(ai, { y: 12, opacity: 0, duration: .4 * K, delay: .15 * K, ease: "power3.out" });
  const tick = $(".think", ai), tr = $(".trace", ai), timeEl = $(".time", tick);
  setLabel(tick, "Thinking");
  scrollDown();

  const clock = { ms: 0 };
  const drawClock = () => (timeEl.textContent = `${(clock.ms / 1000).toFixed(1)}s`);
  let run;
  try {
    run = await ask(question, decider);
    for (const [i, e] of run.trace.entries()) {
      const next = run.trace[i + 1];
      const lab = label(e, next);
      if (lab) setLabel(tick, lab);
      const dur = Math.min(1.3, Math.max(.5, (e.ms || 500) / 3500));
      gsap.to(clock, { ms: clock.ms + (e.ms || 0), duration: dur * K, ease: "none", onUpdate: drawClock });
      tr.insertAdjacentHTML("beforeend", `<li><b>${NAME[e.node] || esc(e.node)}</b><span>${esc(e.detail || (e.calc ? `${e.calc.id} = ${e.calc.value}` : ""))}</span><span class="mono">${e.model ? `${esc(e.model)} · ${e.ms} ms` : ""}</span></li>`);
      if (e.node === "gate") {
        if (!$(".src", ai) && run.pages.length) { await revealSources($(".sources", ai), run.pages); scrollDown(); }
        for (const rd of e.rounds || []) {
          setLabel(tick, `Checking evidence · round ${rd.round} · ${rd.enough.toFixed(2)}${rd.enough >= .7 ? " ✓ enough" : ""}`);
          await wait(.55);
        }
      }
      await wait(dur);
    }
    // collapse the ticker into a summary
    tick.classList.add("done");
    setLabel(tick, `Thought for ${(run.total_ms / 1000).toFixed(1)}s · ${run.trace.filter((e) => e.model).length} model calls · $${run.total_cost.toFixed(4)}`);
    timeEl.innerHTML = `<svg class="chev" width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.5"><path d="m3.5 2 3 3-3 3"/></svg>`;
    tick.addEventListener("click", () => { const open = tr.classList.toggle("open"); tick.setAttribute("aria-expanded", open); });

    // stream the answer
    const ans = $(".answer", ai);
    ans.innerHTML = answerHTML(run.answer) + '<span class="caret"></span>';
    await new Promise((r) => gsap.to($$(".w", ans), { opacity: 1, y: 0, filter: "blur(0px)", duration: .3 * K, stagger: .035 * K,
      ease: "power2.out", onUpdate: scrollDown, onComplete: r }));
    $(".caret", ans)?.remove();

    const extra = $(".extra", ai);
    const calc = run.trace.find((e) => e.calc)?.calc;
    if (calc) {
      const ins = Object.entries(calc.inputs).map(([k, v]) => `${k} = <span class="eq">${v.toLocaleString()}</span>`).join("<br>");
      extra.insertAdjacentHTML("beforeend", `<div class="calc mono">${esc(calc.id)}: <span class="eq">${esc(calc.formula)}</span><br>${ins}<br>→ <span class="res" data-res>0.00</span> ${esc(calc.unit)} <span class="faint">· Python did the maths</span></div>`);
      const n = { v: 0 };
      gsap.from($(".calc", extra), { opacity: 0, y: 6, duration: .35 * K });
      gsap.to(n, { v: calc.value, duration: 1 * K, ease: "power2.out", onUpdate: () => ($("[data-res]", extra).textContent = n.v.toFixed(2)) });
    }
    if (run.outcome === "abstained") {
      extra.insertAdjacentHTML("beforeend", `<div class="abstain-note"><b>Abstained.</b> ${esc(run.reason || "")}</div>`);
      gsap.from($(".abstain-note", extra), { opacity: 0, x: -6, duration: .4 * K });
    }
    gsap.to($(".actions", ai), { opacity: 1, duration: .4 * K, delay: .3 * K });
    scrollDown();
  } catch (err) {
    tick.classList.add("done"); setLabel(tick, `Error: ${err.message}`);
  }

  // interactions
  ai.addEventListener("mouseover", (e) => { const b = e.target.closest(".cite"); if (b) $(`.src[data-p="${b.dataset.p}"]`, ai)?.classList.add("hl"); });
  ai.addEventListener("mouseout", (e) => { const b = e.target.closest(".cite"); if (b) $(`.src[data-p="${b.dataset.p}"]`, ai)?.classList.remove("hl"); });
  ai.addEventListener("click", (e) => {
    const a = e.target.closest(".act"); if (!a || !run) return;
    if (a.dataset.act === "copy") { navigator.clipboard?.writeText(run.answer); a.textContent = "Copied"; setTimeout(() => (a.textContent = "Copy"), 1200); }
    if (a.dataset.act === "map") onDone?.(run, true);
  });
  if (run) onDone?.(run, false);
  return run;
}

const $$ = (s, r = document) => [...r.querySelectorAll(s)];
export { isDemo };
