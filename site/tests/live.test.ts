import { describe, expect, it } from "vitest";
import { checkQuestion, pollJob, startJob, type Job } from "@/lib/live";

const BASE = "https://api.example.test";
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const noSleep = () => Promise.resolve();

describe("checkQuestion", () => {
  it("rejects empty and over-long questions, accepts normal ones", () => {
    expect(checkQuestion("   ")).toMatch(/Type a question/);
    expect(checkQuestion("x".repeat(501))).toMatch(/under 500/);
    expect(checkQuestion("  What was 3M's FY2022 capex?  ")).toBeNull();
  });
});

describe("startJob", () => {
  it("posts the trimmed question and mode, returns the job id", async () => {
    let sent: { url: string; body: unknown } | null = null;
    const f = (async (url: string, init?: RequestInit) => {
      sent = { url, body: JSON.parse(String(init?.body)) };
      return json(202, { job_id: "abc" });
    }) as typeof fetch;
    await expect(startJob("  hi there ", "always", f, BASE)).resolves.toBe("abc");
    expect(sent).toEqual({ url: `${BASE}/ask`, body: { question: "hi there", mode: "always" } });
  });

  it("turns the daily cap and other errors into readable messages", async () => {
    const capped = (async () => json(429, { message: "Daily limit reached." })) as typeof fetch;
    await expect(startJob("q", "careful", capped, BASE)).rejects.toThrow("Daily limit reached.");
    const broken = (async () => new Response("oops", { status: 500 })) as typeof fetch;
    await expect(startJob("q", "careful", broken, BASE)).rejects.toThrow(/error 500/);
  });
});

describe("pollJob", () => {
  it("reports every snapshot and stops when the job is done", async () => {
    const snaps: Job[] = [
      { job_id: "j", status: "running", steps: [] },
      { job_id: "j", status: "running", steps: [{ node: "search", detail: "Searched", ms: 10 }] },
      { job_id: "j", status: "done", steps: [{ node: "search", detail: "Searched", ms: 10 }], result: undefined },
    ];
    let i = 0;
    const f = (async () => json(200, snaps[Math.min(i++, snaps.length - 1)])) as typeof fetch;
    const seen: string[] = [];
    const final = await pollJob("j", (j) => seen.push(`${j.status}:${j.steps.length}`), { f, base: BASE, sleep: noSleep });
    expect(final.status).toBe("done");
    expect(seen).toEqual(["running:0", "running:1", "done:1"]);
  });

  it("rides out a short network blip but gives up after repeated failures", async () => {
    let calls = 0;
    const flaky = (async () => (++calls === 1 ? new Response("", { status: 502 }) : json(200, { job_id: "j", status: "done", steps: [] }))) as typeof fetch;
    await expect(pollJob("j", () => {}, { f: flaky, base: BASE, sleep: noSleep })).resolves.toMatchObject({ status: "done" });
    const dead = (async () => new Response("", { status: 502 })) as typeof fetch;
    await expect(pollJob("j", () => {}, { f: dead, base: BASE, sleep: noSleep })).rejects.toThrow(/error 502/);
  });
});
