// While the audio pre-load runs, pages don't look audio up themselves: the
// pre-load is already spending the catalogues' request budgets on the same
// releases, so play uses only what's been found (your library, saved
// previews, ones looked up before). These say so, instead of "no audio",
// and the header carries a button with its progress (PrewarmButton).
import { useQuery } from "@tanstack/react-query";
import { LuHourglass, LuX } from "react-icons/lu";
import { Popover } from "radix-ui";
import { toast } from "sonner";
import { api } from "../api";
import { Button } from "./ui/button";

/** The pre-load's state, shared with Settings (same query key). */
export function usePrewarm() {
  const { data } = useQuery({
    queryKey: ["prewarm"],
    queryFn: () => api.prewarmStatus(),
    refetchInterval: (q) => (q.state.data?.running ? 5000 : 30000),
  });
  return data;
}

/**
 * A small button in the header while the pre-load runs: its progress at a
 * glance, and a tap opens what it means (play is limited until it's done).
 */
export function PrewarmButton() {
  const data = usePrewarm();
  if (!data?.running) return null;
  const progress = data.total ? `${data.done}/${data.total}` : null;
  return (
    <Popover.Root>
      <Popover.Trigger asChild>
        <Button
          variant="ghost"
          size="sm"
          className="shrink-0 gap-1.5 text-muted-foreground tabular-nums"
          aria-label={`Pre-loading audio${progress ? `, ${data.done} of ${data.total}` : ""}`}
        >
          <LuHourglass aria-hidden className="motion-safe:animate-pulse" />
          {progress ?? "Pre-loading"}
        </Button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          aria-label="Pre-loading audio"
          align="end"
          sideOffset={6}
          collisionPadding={12}
          className="z-50 w-[min(22rem,calc(100vw-1.5rem))] rounded-lg border bg-popover p-4 text-sm text-popover-foreground"
        >
          <div className="mb-1 flex items-start justify-between gap-3">
            <p className="font-medium">
              Pre-loading audio{progress ? ` (${progress})` : ""}
            </p>
            <Popover.Close asChild>
              <Button variant="ghost" size="icon-xs" aria-label="Close" className="-mt-1 -mr-2">
                <LuX />
              </Button>
            </Popover.Close>
          </div>
          <p className="text-muted-foreground">
            Until it's done, play uses only audio that's already been found -- your library,
            saved previews and ones looked up before -- so the sites' request limits aren't
            exceeded. Everything else can be played once it finishes.
          </p>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

export function pausedMessage(what: string): string {
  return `The audio pre-load is running, so ${what} won't be looked up until it's done.`;
}

/**
 * Nothing played for *what*: say it's the pre-load holding lookups back when
 * that's why, else that there's no audio.
 */
export function explainNoAudio(what: string, fallback: string) {
  api
    .prewarmStatus()
    .then((s) => (s.running ? toast.info(pausedMessage(what)) : toast.error(fallback)))
    .catch(() => toast.error(fallback));
}
