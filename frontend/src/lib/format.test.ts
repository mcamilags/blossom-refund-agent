import { describe, expect, it } from "vitest";
import { day, firstName, money, tinyMoney } from "./format";

describe("format", () => {
  it("formats money with a real minus sign", () => {
    expect(money(-60)).toBe("−$60.00");
    expect(money(1400, true)).toBe("+$1,400.00");
  });
  it("shows a model bill under a cent without rounding it to $0.00", () => {
    expect(tinyMoney(0.004716)).toBe("$0.0047");
    expect(tinyMoney(0.12)).toBe("$0.12");
  });
  it("reads date-only strings as local dates", () => {
    expect(day("2026-09-14")).toBe("Sep 14");
  });
  it("uses the first name", () => {
    expect(firstName("Ana Torres")).toBe("Ana");
  });
});
