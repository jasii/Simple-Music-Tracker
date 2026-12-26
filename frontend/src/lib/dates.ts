// Release dates that are only known to the month or the year. The server puts
// their `normalized_date` at the end of that period, which is for sorting: it
// is not the day the record comes out, so it is never shown as one.

export type DatePrecision = "day" | "month" | "year";

export interface Dated {
  normalized_date?: string | null;
  date_precision?: DatePrecision;
}

/** How exact a date is: as the server says, else by how much of it there is. */
export function datePrecision(r: Dated): DatePrecision {
  if (r.date_precision) return r.date_precision;
  const length = r.normalized_date?.length;
  return length === 4 ? "year" : length === 7 ? "month" : "day";
}

/** The date cut to what is known: "2027-03-31" as a month is "2027-03". */
export function releaseDate(r: Dated): string | null {
  if (!r.normalized_date) return null;
  const keep = { day: 10, month: 7, year: 4 }[datePrecision(r)];
  return r.normalized_date.slice(0, keep);
}
