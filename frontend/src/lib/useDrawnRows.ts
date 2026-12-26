import { useEffect, useRef, useState } from "react";

// Discover can list hundreds of releases, each with its cover and source
// icons; drawing them all at once made switching to and from the page slow
// (on a phone, seconds). It draws this many, then more as you near the end.
const PAGE_ROWS = 30;

// Remembered across visits, so coming back to a page (and its scroll
// position) finds as many rows drawn as when you left.
const drawnRows = new Map<string, number>();

/**
 * How many of a long list to draw: *PAGE_ROWS* at first, another batch each
 * time the returned sentinel comes within a couple of screens of view. *reset*
 * starts over (a new filter or sort); *need* is a row index that must be drawn
 * (the one playing, as the player walks down the list). *list* names which
 * list's count is remembered.
 */
export function useDrawnRows(total: number, reset: unknown, need: number, list = "discover") {
  const [count, setCount] = useState(() => drawnRows.get(list) ?? PAGE_ROWS);
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    setCount(PAGE_ROWS);
  }, [reset]);
  useEffect(() => {
    if (need >= count) setCount(need + PAGE_ROWS);
  }, [need, count]);
  useEffect(() => {
    drawnRows.set(list, count);
  }, [list, count]);
  const sentinel = useRef<HTMLDivElement>(null);
  const more = count < total;
  useEffect(() => {
    const el = sentinel.current;
    if (!el || !more || typeof IntersectionObserver === "undefined") return;
    const watcher = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) setCount((n) => n + PAGE_ROWS);
      },
      { rootMargin: "1500px 0px" },
    );
    watcher.observe(el);
    return () => watcher.disconnect();
  }, [more, count]);
  return { count, sentinel, more };
}
