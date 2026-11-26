import { describe, expect, it } from "vitest";
import { runSource, runs } from "@/data/runs";
import { frozen } from "@/data/results";

describe("recorded runs for the chat demo", () => {
  it("comes from the run the site's headline numbers come from", () => {
    // dev_v1 produced the logged dev numbers (28 answered, 22 correct). Change both together or neither.
    expect(runSource).toBe("dev_v1");
  });

  it("shows failures as well as successes, so the demo cannot oversell", () => {
    const verdicts = runs.map((r) => r.verdict);
    expect(verdicts).toContain("correct");
    expect(verdicts).toContain("incorrect");
    expect(verdicts).toContain("abstained");
  });

  it("has unique questions with the steps of a full run", () => {
    expect(new Set(runs.map((r) => r.id)).size).toBe(runs.length);
    for (const r of runs) {
      const kinds = r.steps.map((s) => s.kind);
      expect(kinds[0]).toBe("rewrite");
      expect(kinds).toContain("search");
      expect(kinds).toContain("gate");
      expect(kinds).toContain("write");
      expect(kinds[kinds.length - 1]).toBe("check");
    }
  });

  it("keeps outcome and verdict consistent", () => {
    for (const r of runs) {
      expect(r.outcome === "abstained").toBe(r.verdict === "abstained");
      if (r.outcome === "abstained") {
        expect(r.reason).toBeTruthy();
        expect(r.answer).toMatch(/not confident enough/i);
      } else {
        expect(r.kept.length).toBeGreaterThan(0);
      }
    }
  });

  it("an abstention follows a failed check, never a passing one", () => {
    for (const r of runs.filter((x) => x.outcome === "abstained")) {
      const last = r.steps[r.steps.length - 1];
      expect(last.kind).toBe("check");
      if (last.kind === "check") expect(last.failed.length).toBeGreaterThan(0);
    }
  });

  it("answers only after the gate said there was enough evidence", () => {
    for (const r of runs.filter((x) => x.outcome === "answered")) {
      const gates = r.steps.flatMap((s) => (s.kind === "gate" ? [s] : []));
      expect(gates.length).toBeGreaterThan(0);
      expect(gates[gates.length - 1].enough).toBeGreaterThanOrEqual(frozen.enoughThreshold);
    }
  });

  it("only passes a check when the weakest claim clears the frozen threshold", () => {
    for (const r of runs.filter((x) => x.outcome === "answered")) {
      const last = r.steps[r.steps.length - 1];
      if (last.kind === "check" && last.lowestSupport !== null) expect(last.lowestSupport).toBeGreaterThanOrEqual(frozen.factThreshold);
    }
  });

  it("has no replacement characters from a bad text encoding", () => {
    expect(JSON.stringify(runs)).not.toContain("�");
  });
});
