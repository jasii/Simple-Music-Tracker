// Shared agenda (week-by-week) and calendar (month grid) rendering, used by the
// Upcoming and Discover pages. Ported from app/static/relview.js. Items each
// carry a `normalized_date` (YYYY-MM-DD); callers supply how to render a row.
// A date known only to the month or year (see lib/dates) is never put on a day.
import { createContext, useContext, useEffect, useRef, useState, type ComponentProps, type ReactNode, type Ref } from "react";
import { useLocation } from "react-router";
import { LuCalendarDays, LuChevronDown, LuChevronLeft, LuChevronRight, LuListTree } from "react-icons/lu";
import { Button } from "./ui/button";
import { Calendar as DayCalendar, CalendarDayButton } from "./ui/calendar";
import { Card, CardContent } from "./ui/card";
import { Tooltip, TooltipContent, TooltipTrigger } from "./ui/tooltip";
import { datePrecision, releaseDate, type Dated } from "../lib/dates";
import { formatDate } from "../lib/format";

export type DatedItem = Dated;

function iso(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}
function parseISO(s: string): Date {
  return new Date(s + "T00:00:00");
}
function weekStart(d: Date): Date {
  const x = new Date(d);
  x.setHours(0, 0, 0, 0);
  x.setDate(x.getDate() - x.getDay());
  return x;
}
function fmtRange(start: Date, end: Date): string {
  const opts: Intl.DateTimeFormatOptions = { month: "short", day: "numeric" };
  return `${start.toLocaleDateString(undefined, opts)} – ${end.toLocaleDateString(undefined, opts)}`;
}
function fmtDay(isoStr: string): string {
  return parseISO(isoStr).toLocaleDateString(undefined, {
    weekday: "short",
    month: "short",
    day: "numeric",
  });
}

export function Agenda<T extends DatedItem>({
  items,
  renderItem,
  emptyMsg,
}: {
  items: T[];
  renderItem: (item: T, key: number) => ReactNode;
  emptyMsg?: ReactNode;
}) {
  const dated = items.filter((r) => r.normalized_date);
  const undated = items.filter((r) => !r.normalized_date);
  if (!dated.length && !undated.length) {
    return <p className="text-muted-foreground">{emptyMsg || "Nothing to show."}</p>;
  }
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const thisWeek = weekStart(today).getTime();

  const onDay = dated.filter((r) => datePrecision(r) === "day");
  const buckets = new Map<number, T[]>();
  onDay.forEach((r) => {
    const ws = weekStart(parseISO(r.normalized_date!)).getTime();
    if (!buckets.has(ws)) buckets.set(ws, []);
    buckets.get(ws)!.push(r);
  });
  const weeks = Array.from(buckets.keys()).sort((a, b) => a - b);

  // "March 2027" or "2027": a group of its own at the end of that period.
  const periods = new Map<string, T[]>();
  dated.filter((r) => datePrecision(r) !== "day").forEach((r) => {
    const k = releaseDate(r)!;
    if (!periods.has(k)) periods.set(k, []);
    periods.get(k)!.push(r);
  });
  // "2027-03-99" sorts after every day in March, "2027-99" after all of 2027.
  const endOf = (period: string) => period + "-99";
  const pending = Array.from(periods.keys()).sort((a, b) => endOf(a).localeCompare(endOf(b)));

  let keyN = 0;
  const heading = "mb-2 border-b pb-1 text-lg";
  const periodSection = (period: string) => (
    <section key={period}>
      <h2 className={heading}>
        <span className="text-muted-foreground">{formatDate(period)}</span>
      </h2>
      {periods.get(period)!.map((r) => renderItem(r, keyN++))}
    </section>
  );
  const sections: ReactNode[] = [];
  for (const ws of weeks) {
    // Any period that ended before this week's first release goes above it.
    const first = buckets.get(ws)!.map((r) => r.normalized_date!).sort()[0]!;
    while (pending.length && endOf(pending[0]!) < first) sections.push(periodSection(pending.shift()!));
    const start = new Date(ws);
    const end = new Date(ws);
    end.setDate(end.getDate() + 6);
    const diff = Math.round((ws - thisWeek) / (7 * 86400000));
    let rel = "";
    if (diff === 0) rel = "This week";
    else if (diff === 1) rel = "Next week";
    else if (diff > 1) rel = `In ${diff} weeks`;
    else if (diff === -1) rel = "Last week";
    // Group the week's releases by day, with a day subheading.
    const dayBuckets = new Map<string, T[]>();
    buckets.get(ws)!.forEach((r) => {
      const k = r.normalized_date!;
      if (!dayBuckets.has(k)) dayBuckets.set(k, []);
      dayBuckets.get(k)!.push(r);
    });
    sections.push(
      <section key={ws}>
        <h2 className={heading}>
          {rel && <span className="mr-2 font-bold">{rel}</span>}
          <span className="text-muted-foreground">{fmtRange(start, end)}</span>
        </h2>
        {Array.from(dayBuckets.keys())
          .sort()
          .map((dayIso) => (
            <div key={dayIso} className="mt-3">
              <p className="mb-1 text-sm font-semibold text-muted-foreground">{fmtDay(dayIso)}</p>
              {dayBuckets.get(dayIso)!.map((r) => renderItem(r, keyN++))}
            </div>
          ))}
      </section>,
    );
  }
  while (pending.length) sections.push(periodSection(pending.shift()!));

  return (
    <div className="flex flex-col gap-6">
      {sections}
      {undated.length > 0 && (
        <section>
          <h2 className={heading}>
            <span className="text-muted-foreground">Date TBA</span>
          </h2>
          {undated.map((r) => renderItem(r, keyN++))}
        </section>
      )}
    </div>
  );
}

// The day picked on a calendar, per history entry (sessionStorage), so opening
// a record and coming back lands on the same highlighted day rather than
// jumping back to today.
const CAL_DAYS_KEY = "smtCalendarDays";
function readCalDays(): Record<string, string> {
  try {
    return JSON.parse(sessionStorage.getItem(CAL_DAYS_KEY) || "{}");
  } catch {
    return {};
  }
}
function rememberCalDay(entry: string, day: string) {
  try {
    const days = readCalDays();
    days[entry] = day;
    // Newest last; keep the store small.
    const keys = Object.keys(days);
    for (const k of keys.slice(0, Math.max(0, keys.length - 100))) delete days[k];
    sessionStorage.setItem(CAL_DAYS_KEY, JSON.stringify(days));
  } catch {
    /* blocked storage: the calendar just opens on today */
  }
}

// The releases on each day, for the day buttons. In context, and the button at
// module level: one defined inside Calendar would be a new component on every
// render, rebuilding each button and dropping keyboard focus.
const DayMarks = createContext<Record<string, { count: number; dots: string[] }>>({});

// The regular shadcn day button, with a colored dot per source under the number
// when that day has releases.
function DayButton({ children, modifiers, day, ...props }: ComponentProps<typeof CalendarDayButton>) {
  const marks = useContext(DayMarks)[iso(day.date)];
  return (
    <CalendarDayButton day={day} modifiers={modifiers} {...props}>
      {children}
      {marks && (
        <span className="flex gap-0.5">
          <span className="sr-only">
            {marks.count} release{marks.count === 1 ? "" : "s"}
          </span>
          {marks.dots.map((c, i) => (
            <span key={i} aria-hidden="true" className={"size-1.5 rounded-full " + c} />
          ))}
        </span>
      )}
    </CalendarDayButton>
  );
}
// The wrapper and arrows too: ui/calendar builds its own inside its render, and
// a new wrapper each time rebuilds the whole grid under the focused day.
function Root({ rootRef, ...props }: ComponentProps<"div"> & { rootRef?: Ref<HTMLDivElement> }) {
  return <div data-slot="calendar" ref={rootRef} {...props} />;
}
function Chevron({ className, orientation }: { className?: string; orientation?: "up" | "down" | "left" | "right" }) {
  const Icon = orientation === "left" ? LuChevronLeft : orientation === "right" ? LuChevronRight : LuChevronDown;
  return <Icon className={"size-4 " + (className ?? "")} aria-hidden />;
}
const DAY_COMPONENTS = { Root, Chevron, DayButton };

export function Calendar<T extends DatedItem>({
  items,
  renderEvent,
  itemDots,
}: {
  items: T[];
  // Render one item in the selected-day list under the calendar.
  renderEvent: (item: T, key: number) => ReactNode;
  // Tailwind bg color class(es) for this item's day dot(s) (e.g. source colors).
  itemDots?: (item: T) => string[];
}) {
  const now = new Date();
  const entry = useLocation().key;
  const [month, setMonth] = useState(() => new Date());
  const [selected, setSelectedState] = useState<Date | undefined>(undefined);
  const didInit = useRef(false);
  function setSelected(d: Date | undefined) {
    setSelectedState(d);
    if (d) rememberCalDay(entry, iso(d));
  }

  // Bucket releases by YYYY-MM-DD, then collapse each day to its distinct dots.
  const byDay: Record<string, T[]> = {};
  items.forEach((r) => {
    if (r.normalized_date && datePrecision(r) === "day") (byDay[r.normalized_date] = byDay[r.normalized_date] || []).push(r);
  });
  const marks: Record<string, { count: number; dots: string[] }> = {};
  for (const [d, list] of Object.entries(byDay)) {
    const colors = new Set<string>();
    list.forEach((it) => (itemDots ? itemDots(it) : ["bg-foreground"]).forEach((c) => colors.add(c)));
    marks[d] = { count: list.length, dots: Array.from(colors) };
  }
  // Releases due some time in the month on screen, or its year: listed under
  // the grid, since there is no day to mark.
  const thisMonth = iso(month).slice(0, 7);
  const sometime = [thisMonth, thisMonth.slice(0, 4)]
    .map((period) => ({
      period,
      list: items.filter((r) => datePrecision(r) !== "day" && releaseDate(r) === period),
    }))
    .filter((g) => g.list.length);

  const selectedItems = selected ? byDay[iso(selected)] || [] : [];

  // Days that actually have releases, sorted. Powers disabling empty days and
  // the prev/next jumps that skip straight to the next/previous day with data.
  const dataDays = Object.keys(byDay).sort();
  const refIso = selected ? iso(selected) : iso(now);
  const prevDay = [...dataDays].reverse().find((d) => d < refIso);
  const nextDay = dataDays.find((d) => d > refIso);
  function jumpTo(isoStr: string) {
    const d = parseISO(isoStr);
    setSelected(d);
    setMonth(d);
  }
  function goToday() {
    const t = new Date();
    setSelected(t);
    setMonth(t);
  }

  // On first load (once releases arrive), open on the day with data closest to
  // today and select it, so the list below isn't empty on arrival.
  useEffect(() => {
    if (didInit.current || !dataDays.length) return;
    // Back on a page visited before: its day, as it was left.
    const saved = readCalDays()[entry];
    if (saved) {
      const dt = parseISO(saved);
      setSelectedState(dt);
      setMonth(dt);
      didInit.current = true;
      return;
    }
    const todayMs = parseISO(iso(now)).getTime();
    let best = dataDays[0];
    let bestDiff = Infinity;
    for (const d of dataDays) {
      const diff = Math.abs(parseISO(d).getTime() - todayMs);
      if (diff < bestDiff) { bestDiff = diff; best = d; }
    }
    const dt = parseISO(best);
    setSelectedState(dt);
    setMonth(dt);
    didInit.current = true;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [items]);

  return (
    <div className="flex flex-col items-center gap-4">
      <Card className="w-fit p-0">
        <CardContent className="p-0">
          <DayMarks.Provider value={marks}>
            <DayCalendar
              mode="single"
              selected={selected}
              onSelect={setSelected}
              month={month}
              onMonthChange={setMonth}
              showOutsideDays
              fixedWeeks
              // Only days with releases are clickable.
              disabled={(date) => !byDay[iso(date)]}
              captionLayout="dropdown"
              startMonth={new Date(now.getFullYear() - 1, 0)}
              endMonth={new Date(now.getFullYear() + 2, 11)}
              className="[--cell-size:--spacing(10)] md:[--cell-size:--spacing(12)]"
              components={DAY_COMPONENTS}
            />
          </DayMarks.Provider>
        </CardContent>
      </Card>

      {/* Jump straight to the previous / next day that has releases. */}
      <div className="flex items-center justify-center gap-2">
        <Button
          variant="outline"
          size="icon-sm"
          aria-label="Previous release day"
          disabled={!prevDay}
          onClick={() => prevDay && jumpTo(prevDay)}
        >
          <LuChevronLeft />
        </Button>
        <Button variant="outline" size="sm" onClick={goToday}>Today</Button>
        <Button
          variant="outline"
          size="icon-sm"
          aria-label="Next release day"
          disabled={!nextDay}
          onClick={() => nextDay && jumpTo(nextDay)}
        >
          <LuChevronRight />
        </Button>
      </div>

      {sometime.map(({ period, list }) => (
        <div key={period} className="w-full max-w-sm">
          <h2 className="mb-2 text-sm font-medium">{formatDate(period)}</h2>
          <div className="flex flex-col gap-1.5">{list.map((r, i) => renderEvent(r, i))}</div>
        </div>
      ))}

      {selected && (
        <div className="w-full max-w-sm">
          <p className="mb-2 text-sm font-medium">
            {selected.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" })}
          </p>
          {selectedItems.length === 0 ? (
            <p className="text-sm text-muted-foreground">No releases this day.</p>
          ) : (
            <div className="flex flex-col gap-1.5">{selectedItems.map((r, i) => renderEvent(r, i))}</div>
          )}
        </div>
      )}
    </div>
  );
}

export function ViewToggle({
  view,
  onChange,
}: {
  view: "agenda" | "calendar";
  onChange: (v: "agenda" | "calendar") => void;
}) {
  return (
    <div className="flex gap-1">
      <Tooltip>
        <TooltipTrigger asChild>
          <Button
            aria-label="Agenda"
            size="icon-sm"
            variant={view === "agenda" ? "secondary" : "ghost"}
            onClick={() => onChange("agenda")}
          >
            <LuListTree />
          </Button>
        </TooltipTrigger>
        <TooltipContent>Agenda</TooltipContent>
      </Tooltip>
      <Tooltip>
        <TooltipTrigger asChild>
          <Button
            aria-label="Calendar"
            size="icon-sm"
            variant={view === "calendar" ? "secondary" : "ghost"}
            onClick={() => onChange("calendar")}
          >
            <LuCalendarDays />
          </Button>
        </TooltipTrigger>
        <TooltipContent>Calendar</TooltipContent>
      </Tooltip>
    </div>
  );
}
