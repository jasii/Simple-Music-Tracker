// Shared status text colours: darker shade on light backgrounds, lighter on
// dark, so status text keeps enough contrast in both themes.
export type StatusTone = "ok" | "warn" | "bad" | "info";

const TEXT: Record<StatusTone, string> = {
  ok: "text-success",
  warn: "text-warning",
  bad: "text-destructive",
  info: "text-brand",
};

const BORDER: Record<StatusTone, string> = {
  ok: "border-success/40",
  warn: "border-warning/40",
  bad: "border-destructive/40",
  info: "border-brand/40",
};

export const statusText = (tone: StatusTone): string => TEXT[tone];

// Outlined badge classes (border + text) for a status tone.
export const statusBadge = (tone: StatusTone): string => `${BORDER[tone]} ${TEXT[tone]}`;
