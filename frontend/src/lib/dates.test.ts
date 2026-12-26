import { expect, test } from "vitest";
import { datePrecision, releaseDate } from "./dates";
import { formatDate } from "./format";

test("a partial date is cut to what is known", () => {
  expect(releaseDate({ normalized_date: "2027-03-31", date_precision: "month" })).toBe("2027-03");
  expect(releaseDate({ normalized_date: "2027-12-31", date_precision: "year" })).toBe("2027");
  expect(releaseDate({ normalized_date: "2027-03-31", date_precision: "day" })).toBe("2027-03-31");
  expect(releaseDate({ normalized_date: null })).toBeNull();
  expect(datePrecision({ normalized_date: "2027-03" })).toBe("month");
});

test("a month or a year is named, not turned into a day", () => {
  const month = new Date(2027, 2, 1).toLocaleDateString(undefined, { month: "long", year: "numeric" });
  expect(formatDate("2027-03")).toBe(month);
  expect(formatDate("2027")).toBe("2027");
  expect(formatDate(null)).toBe("date TBA");
});
