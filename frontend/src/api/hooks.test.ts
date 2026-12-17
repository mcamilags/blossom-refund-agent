import { describe, expect, it } from "vitest";
import { runFinished } from "./hooks";
import type { CaseDetail } from "./types";

const withRun = (state: CaseDetail["run"]["state"]) =>
  ({ run: { state, steps: [] } }) as unknown as CaseDetail;

describe("runFinished", () => {
  it("is true only when a running check stops", () => {
    expect(runFinished(withRun("running"), withRun("done"))).toBe(true);
    expect(runFinished(withRun("running"), withRun("failed"))).toBe(true);
    expect(runFinished(withRun("running"), withRun("running"))).toBe(false);
    expect(runFinished(withRun("done"), withRun("done"))).toBe(false);
    expect(runFinished(undefined, withRun("done"))).toBe(false);
  });
});
