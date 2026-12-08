import { beforeEach, describe, expect, it } from "vitest";
import { fmtDate, idempotencyKeyFor, toDatetimeLocal } from "./format.js";

describe("format utilities", () => {
  beforeEach(() => {
    sessionStorage.clear();
  });

  it("idempotencyKeyFor returns the same persisted key per hold and distinct keys across holds", () => {
    const k1a = idempotencyKeyFor("hold-1");
    const k1b = idempotencyKeyFor("hold-1");
    const k2 = idempotencyKeyFor("hold-2");

    expect(k1a).toBeTruthy();
    expect(k1b).toBe(k1a);
    expect(k2).not.toBe(k1a);
    expect(sessionStorage.getItem("seatsure.idem.hold-1")).toBe(k1a);
  });

  it("toDatetimeLocal formats valid ISO dates and returns empty string for invalid inputs", () => {
    expect(toDatetimeLocal("")).toBe("");
    expect(toDatetimeLocal("not-a-date")).toBe("");
    expect(toDatetimeLocal("2030-06-15T14:30:00Z")).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/);
  });

  it("fmtDate returns a human-readable string", () => {
    expect(fmtDate("2030-06-15T14:30:00Z")).toMatch(/2030/);
  });
});
