import { describe, expect, it } from "vitest";
import { corpus, dev, devQuestions, findings, grader, testRun } from "@/data/results";

const pct = (n: number, d: number) => Math.round((n / d) * 1000) / 10;

describe("test run arithmetic", () => {
  it("adds up", () => {
    expect(testRun.answered + testRun.abstained).toBe(testRun.questions);
    expect(testRun.correct + testRun.wrong).toBe(testRun.answered);
  });

  it("matches the percentages in the findings log", () => {
    expect(pct(testRun.correct, testRun.questions)).toBe(testRun.accuracy.value);
    expect(pct(testRun.correct, testRun.answered)).toBe(testRun.selective.value);
    expect(pct(testRun.abstained, testRun.questions)).toBe(testRun.abstainRate);
  });

  it("keeps each estimate inside its own interval", () => {
    for (const m of [testRun.accuracy, testRun.selective]) {
      expect(m.lo).toBeLessThan(m.value);
      expect(m.value).toBeLessThan(m.hi);
    }
  });

  it("reports cost per question consistent with the total", () => {
    expect(Math.round((testRun.listCostTotal / testRun.questions) * 10000) / 10000).toBe(testRun.listCostPerQuestion);
  });
});

describe("development comparison arithmetic", () => {
  it.each(dev)("$id adds up and matches its percentages", (d) => {
    expect(d.answered + d.abstained).toBe(devQuestions);
    expect(pct(d.correct, devQuestions)).toBe(d.accuracy);
    expect(pct(d.correct, d.answered)).toBe(d.selective);
  });

  it("only gated configurations abstain", () => {
    for (const d of dev) expect(d.abstained > 0).toBe(d.gated);
  });

  it("shows the trade the site claims: gating raises accuracy-when-answering and lowers coverage", () => {
    const ungated = dev.filter((d) => !d.gated);
    const gated = dev.filter((d) => d.gated);
    expect(Math.min(...gated.map((d) => d.selective))).toBeGreaterThan(Math.max(...ungated.map((d) => d.selective)));
    expect(Math.max(...gated.map((d) => d.answered))).toBeLessThan(Math.min(...ungated.map((d) => d.answered)));
  });
});

describe("corpus, grader and findings", () => {
  it("splits the questions", () => {
    expect(corpus.dev + corpus.test).toBe(corpus.questions);
    expect(corpus.dev).toBe(devQuestions);
    expect(corpus.test).toBe(testRun.questions);
  });

  it("picked the grader that agreed more with the owner's labels", () => {
    expect(grader.chosen.agreed).toBeGreaterThan(grader.runnerUp.agreed);
    expect(grader.chosen.kappa).toBeGreaterThan(grader.runnerUp.kappa);
  });

  it("gives every finding a date, a title, a takeaway and a badge", () => {
    expect(findings.length).toBeGreaterThanOrEqual(5);
    for (const f of findings) {
      expect(f.date).toMatch(/^2026-11-\d\d$/);
      for (const text of [f.title, f.takeaway, f.badge]) expect(text.length).toBeGreaterThan(3);
    }
  });
});
