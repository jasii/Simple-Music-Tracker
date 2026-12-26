// What stands between the settings form and the fields that edit it: a
// placeholder until the values arrive, saving on leaving a field, and the one
// line that says whether the changes reached the server.
import { Button } from "../../components/ui/button";
import { Skeleton } from "../../components/ui/skeleton";
import { cn } from "../../lib/utils";
import { FieldErrors } from "./shared";
import type { SettingsForm } from "./useSettingsForm";

const isField = (el: EventTarget) => el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement;

export function SettingsGate({ form, children }: { form: SettingsForm; children: React.ReactNode }) {
  if (form.status === "loading") {
    return (
      <div aria-busy="true" aria-label="Loading settings" className="grid gap-3 py-2">
        {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-9 w-full" />)}
      </div>
    );
  }
  if (form.status === "error") {
    return (
      <div role="alert" className="mb-4 flex flex-wrap items-center gap-3">
        <p className="text-sm">Couldn't load the settings. {form.loadError}</p>
        <Button size="sm" variant="outline" onClick={form.retry}>Try again</Button>
      </div>
    );
  }
  return (
    <FieldErrors.Provider value={form.save.errors}>
      <div
        onBlur={(e) => { if (isField(e.target)) form.commit(); }}
        onKeyDown={(e) => { if (e.key === "Enter" && e.target instanceof HTMLInputElement) form.commit(); }}
      >
        {children}
      </div>
    </FieldErrors.Provider>
  );
}

export function SaveStatus({ form, idle = "", className }: {
  form: SettingsForm;
  idle?: string;
  className?: string;
}) {
  const { phase, message } = form.save;
  const text = {
    idle,
    saving: "Saving…",
    saved: "Saved",
    failed: "Couldn't save. Trying again…",
    refused: message,
  }[phase];
  return <p role="status" className={cn("min-h-5 text-sm text-muted-foreground", className)}>{text}</p>;
}
