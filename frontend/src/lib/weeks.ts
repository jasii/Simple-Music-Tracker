// Week maths shared by Discover's and Upcoming's "past weeks" choices. Weeks
// start on Sunday, matching the agenda's week headings.

/** Local midnight at the start of this week, moved back *weeksBack* weeks. */
export function weekStart(weeksBack = 0, now: Date = new Date()): Date {
  const d = new Date(now);
  d.setHours(0, 0, 0, 0);
  d.setDate(d.getDate() - d.getDay() - weeksBack * 7);
  return d;
}

/**
 * A local date as YYYY-MM-DD. Not toISOString(): that converts to UTC, which
 * east of Greenwich turns local midnight into the day before.
 */
export function isoDay(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}
