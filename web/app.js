import { isDemo } from "./api.js";
import { DEMO_RUNS } from "./mock-data.js";
import { buildMap, playRun } from "./map.js";
import { sendMessage } from "./chat.js";
import { startBackground, startScrollFx } from "./fx.js";

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const DECIDERS = [["D0", "Search order", "None · never abstains"], ["D1", "Nemotron reranker", "None · never abstains"],
  ["D2", "Gemini Flash judge", "Gemini Flash"], ["D3", "Decisions API", "Decisions API"], ["D4", "Nemotron reranker", "Decisions API"]];
const SUGGEST = [
  ["3M liquidity", "What is 3M's FY2022 quick ratio, and is it healthy?"],
  ["Foot Locker votes", "Did any Foot Locker board nominee get far more votes against?"],
  ["Ulta dividends", "How much did Ulta Beauty pay in dividends in FY2023?"],
  ["Try your own", "Ask anything. Demo mode knows these three."],
];

/* ---------- chrome ---------- */
const mark = $("#mark-tpl").innerHTML;
$("#brand").insertAdjacentHTML("afterbegin", mark.replace('width="16" height="16"', 'width="20" height="20"'));
$("#empty-mark").innerHTML = mark.replace('width="16" height="16"', 'width="22" height="22"');
if (!isDemo()) $("#mode-badge").innerHTML = '<span class="live-dot"></span>Live';
$("#suggest").innerHTML = SUGGEST.map(([t, q], i) => `<button class="sug" type="button" data-i="${i}"><b>${t}</b><span>${esc(q)}</span></button>`).join("");
$("#bench-rows").innerHTML = DECIDERS.map(([d, rank, gate]) => `<tr><td class="cfg">${d}</td><td class="hide-sm">${rank}</td>
  <td class="hide-sm muted">${gate}</td>${'<td><span class="pend"></span><span>pending</span></td>'.repeat(3)}</tr>`).join("");
gsap.from("#empty > *", { y: 16, opacity: 0, duration: .7, stagger: .08, ease: "power3.out" });

/* ---------- agent graph (below) ---------- */
buildMap($("#map"));
const meters = { time: $("#m-time"), calls: $("#m-calls"), cost: $("#m-cost") };
let lastRun = DEMO_RUNS[2];                       // Ulta shows every loop until the user asks something
const replay = () => { $("#map-q").textContent = lastRun.id; playRun(lastRun, meters); };
$("#replay").addEventListener("click", replay);
gsap.registerPlugin(ScrollTrigger);
ScrollTrigger.create({ trigger: "#map", start: "top 75%", onEnter: replay, onEnterBack: replay });

/* ---------- composer ---------- */
const q = $("#q"), send = $("#send");
let busy = false;
const grow = () => { q.style.height = "auto"; q.style.height = `${Math.min(160, q.scrollHeight)}px`; send.disabled = busy || !q.value.trim(); };
q.addEventListener("input", grow);
q.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#composer").requestSubmit(); } });

async function submit(text) {
  if (busy || !text.trim()) return;
  busy = true; q.value = ""; grow();
  await sendMessage(text.trim(), $("#decider").value, (run, jump) => {
    lastRun = run;
    if (jump) { $("#how").scrollIntoView({ behavior: "smooth" }); setTimeout(replay, 700); }
  });
  busy = false; grow(); q.focus({ preventScroll: true });
}
$("#composer").addEventListener("submit", (e) => { e.preventDefault(); submit(q.value); });

async function typeAndSend(text) {
  if (busy) return;
  $("#composer").classList.add("typing"); q.value = "";
  for (const ch of text) { q.value += ch; grow(); await new Promise((r) => setTimeout(r, 18)); }
  $("#composer").classList.remove("typing");
  await new Promise((r) => setTimeout(r, 250));
  submit(text);
}
$("#suggest").addEventListener("click", (e) => {
  const b = e.target.closest(".sug"); if (!b) return;
  const i = +b.dataset.i;
  if (i === 3) { q.focus(); return; }
  typeAndSend(DEMO_RUNS[i].question);
});
$("#new-chat").addEventListener("click", () => location.reload());

startBackground($("#bg"), $("#top"));
startScrollFx();
