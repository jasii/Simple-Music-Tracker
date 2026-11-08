// Shared status text colours: darker shade on light backgrounds, lighter on
// dark, so status text keeps enough contrast in both themes.
export type StatusTone = "ok" | "warn" | "bad" | "info";

const TEXT: Record<StatusTone, string> = {
  ok: "text-emerald-700 dark:text-emerald-400",
  warn: "text-amber-700 dark:text-amber-400",
  bad: "text-red-700 dark:text-red-400",
  info: "text-sky-700 dark:text-sky-400",
};

const BORDER: Record<StatusTone, string> = {
  ok: "border-emerald-600/40",
  warn: "border-amber-600/40",
  bad: "border-red-600/40",
  info: "border-sky-600/40",
};

export const statusText = (tone: StatusTone): string => TEXT[tone];

// Outlined badge classes (border + text) for a status tone.
export const statusBadge = (tone: StatusTone): string => `${BORDER[tone]} ${TEXT[tone]}`;
