// What the page scrolls in. On desktop that's the window, as usual. On a
// phone it's Layout's #scroll-root element instead, with the document itself
// held still (see global.css): phone browsers slide their toolbar in and out
// while the document scrolls, and Firefox on Android repositions fixed bottom
// UI (the tab bar, the player) a frame behind it, so the bar jumps around.
// With the document not scrolling the toolbar stays put and so does the bar.
export const SCROLL_ROOT_ID = "scroll-root";

// Matches the `sm` breakpoint the CSS switches on.
const PHONE = "(width < 40rem)";

function inner(): HTMLElement | null {
  if (!window.matchMedia(PHONE).matches) return null;
  return document.getElementById(SCROLL_ROOT_ID);
}

export function scrollTop(): number {
  return inner()?.scrollTop ?? window.scrollY;
}

/** How far down the page can scroll right now. */
export function scrollRoom(): number {
  const el = inner();
  if (el) return el.scrollHeight - el.clientHeight;
  return document.documentElement.scrollHeight - window.innerHeight;
}

/** Smooth, unless the system asks for less motion (CSS can't reach a JS scroll). */
export function scrollBehavior(): ScrollBehavior {
  return window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
}

export function scrollToY(y: number, behavior: ScrollBehavior = "auto") {
  const el = inner();
  if (el) el.scrollTo({ top: y, behavior });
  else window.scrollTo({ top: y, behavior });
}

/**
 * Call *cb* when the page scrolls, whichever element is doing it. Listens in
 * the capture phase on the document, which sees both the window's scroll and
 * an element's (element scroll events don't bubble).
 */
export function onPageScroll(cb: () => void): () => void {
  const handler = (e: Event) => {
    const t = e.target;
    if (t === document || t === document.documentElement || (t instanceof HTMLElement && t.id === SCROLL_ROOT_ID)) cb();
  };
  document.addEventListener("scroll", handler, { capture: true, passive: true });
  return () => document.removeEventListener("scroll", handler, { capture: true });
}
