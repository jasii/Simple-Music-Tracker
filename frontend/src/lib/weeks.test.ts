import { describe, expect, it } from "vitest";
import { isoDay, weekStart } from "./weeks";

describe("weekStart", () => {
  // Friday, 13 November 2026, mid-afternoon local time.
  const now = new Date(2026, 10, 13, 15, 30);

  it("is local midnight on the Sunday that starts this week", () => {
    const d = weekStart(0, now);
    expect([d.getFullYear(), d.getMonth(), d.getDate(), d.getHours()]).toEqual([2026, 10, 8, 0]);
  });

  it("moves back whole weeks", () => {
    expect(isoDay(weekStart(2, now))).toBe("2026-10-25");
  });

  it("crosses month and year boundaries", () => {
    expect(isoDay(weekStart(1, new Date(2027, 0, 2)))).toBe("2026-12-20");
  });
});

describe("isoDay", () => {
  it("formats the local date, not the UTC one", () => {
    // Local midnight; toISOString() would give the previous day east of UTC.
    expect(isoDay(new Date(2026, 0, 1, 0, 0))).toBe("2026-01-01");
  });
});
