import { useState } from "react";
import type { DiscoverSourceStatus } from "../../types";
import { Button } from "../../components/ui/button";

/** The line above the list, and which sources failed and why. */
export function SourceStatus({
  line,
  sources,
  onRetry,
}: {
  line: string;
  /** The configured sources. */
  sources: DiscoverSourceStatus[];
  onRetry: (key: string) => Promise<unknown>;
}) {
  const [open, setOpen] = useState(false);
  const [retrying, setRetrying] = useState<string | null>(null);
  const failed = sources.filter((s) => s.error);
  if (!line && !failed.length) return null;
  return (
    <div className="mb-3 text-sm text-muted-foreground">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        {line && <p>{line}</p>}
        {failed.length > 0 && (
          <Button
            size="xs"
            variant="outline"
            className="pointer-coarse:h-8"
            aria-expanded={open}
            aria-controls="discover-failed"
            onClick={() => setOpen((o) => !o)}
          >
            {failed.length} of {sources.length} {sources.length === 1 ? "source" : "sources"} failed
          </Button>
        )}
      </div>
      {open && failed.length > 0 && (
        <ul id="discover-failed" className="mt-2 max-w-xl divide-y rounded-md border">
          {failed.map((s) => (
            <li key={s.key} className="flex items-center gap-3 px-3 py-2">
              <div className="min-w-0 flex-1 wrap-break-word">
                <p className="font-medium text-foreground">{s.label}</p>
                <p>{s.error}</p>
              </div>
              <Button
                size="xs"
                variant="outline"
                className="pointer-coarse:h-8"
                aria-label={`Try ${s.label} again`}
                disabled={retrying === s.key || s.refreshing}
                onClick={() => {
                  setRetrying(s.key);
                  void onRetry(s.key).finally(() => setRetrying(null));
                }}
              >
                {s.refreshing ? "Trying…" : "Try again"}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
