import { describe, expect, it } from "vitest";
import { day, firstName, money } from "./format";

describe("format", () => {
  it("formats money with a real minus sign", () => {
    expect(money(-60)).toBe("−$60.00");
    expect(money(1400, true)).toBe("+$1,400.00");
  });
  it("reads date-only strings as local dates", () => {
    expect(day("2026-09-14")).toBe("Sep 14");
  });
  it("uses the first name", () => {
    expect(firstName("Ana Torres")).toBe("Ana");
  });
});
