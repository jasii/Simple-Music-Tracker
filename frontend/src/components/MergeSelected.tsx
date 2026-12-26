// Merge the artists ticked on the Artists page into one.
//
// The duplicate review only offers groups the app spotted itself; this is for
// the ones it can't ("Aesop Rock and Blockhead" vs "Aesop Rock × Blockhead").
// The user picks which row survives (its follow state and settings stay) and
// which name it ends up with. Merging deletes the other rows, so nothing
// happens until the dialog's own button is pressed.
import { useEffect, useMemo, useRef, useState } from "react";
import { useQueries } from "@tanstack/react-query";
import { toast } from "sonner";
import { api } from "../api";
import { toastError } from "../lib/toastError";
import type { Artist } from "../types";
import { Button } from "./ui/button";
import { Dialog, DialogContent, DialogTitle } from "./ui/dialog";
import { RadioGroup, RadioGroupItem } from "./ui/radio-group";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./ui/select";

/** More than this in one go is almost certainly a mis-click, not one artist. */
export const MERGE_MAX = 20;

function describe(a: Artist): string {
  return [
    a.track_count ? `${a.track_count} tracks` : "no tracks",
    a.owned_albums ? `${a.owned_albums} albums` : null,
    a.subscription !== "none" ? (a.subscription === "notify" ? "following, notifying" : "following") : null,
    a.ignored ? "ignored" : null,
    a.mbid ? "has MBID" : null,
  ].filter(Boolean).join(" · ");
}

/** The row that knows the most: followed, then matched, then the most tracks. */
function bestOf(rows: Artist[]): Artist | undefined {
  const score = (a: Artist) => [
    a.subscription !== "none" ? 1 : 0,
    a.mbid ? 1 : 0,
    a.track_count || 0,
    a.owned_albums || 0,
  ];
  return [...rows].sort((x, y) => {
    const sx = score(x), sy = score(y);
    for (let i = 0; i < sx.length; i++) if (sx[i] !== sy[i]) return sy[i] - sx[i];
    return x.name.localeCompare(y.name);
  })[0];
}

export function MergeSelectedDialog({ open, onOpenChange, ids, onMerged }: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  ids: number[];
  onMerged: (keptId: number) => void;
}) {
  // Ticked rows can be on other pages, so ask for each one rather than
  // relying on the page that's showing.
  const results = useQueries({
    queries: (open ? ids : []).map((id) => ({
      queryKey: ["artist", id],
      queryFn: () => api.artist(id),
      staleTime: 60_000,
    })),
  });
  const loading = results.some((r) => r.isPending);
  const rows = useMemo(
    () => results.map((r) => r.data).filter((a): a is NonNullable<typeof a> => !!a),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [results.map((r) => r.dataUpdatedAt).join(",")],
  );

  const [keepId, setKeepId] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);

  // Each time it opens on a new selection, start from the best guess. Only
  // then: a background refresh must not undo what the user picked.
  const selection = ids.join(",");
  const chosenFor = useRef("");
  useEffect(() => {
    if (!open) {
      chosenFor.current = "";
      return;
    }
    if (loading || chosenFor.current === selection) return;
    const best = bestOf(rows);
    if (!best) return;
    chosenFor.current = selection;
    setKeepId(String(best.id));
    setName(best.name);
  }, [open, loading, selection, rows]);

  const kept = rows.find((a) => String(a.id) === keepId);
  const names = [...new Set(rows.map((a) => a.name))];
  const merged = rows.filter((a) => a !== kept).map((a) => `“${a.name}”`).join(", ");

  function merge() {
    if (!kept) return;
    const sources = rows.filter((a) => a.id !== kept.id).map((a) => a.id);
    if (!sources.length) return;
    setBusy(true);
    api
      .merge(kept.id, sources, name !== kept.name ? name : undefined)
      .then((r: any) => {
        toast.success(`Merged ${sources.length + 1} artists into ${r?.name ?? name}.`);
        onOpenChange(false);
        onMerged(kept.id);
      })
      .catch((e) => toastError(e, "Couldn't merge these artists"))
      .finally(() => setBusy(false));
  }

  return (
    <Dialog open={open} onOpenChange={(v) => !busy && onOpenChange(v)}>
      <DialogContent className="max-h-[86vh] w-[min(94vw,36rem)] overflow-y-auto p-4">
        <DialogTitle>Merge {ids.length} artists</DialogTitle>
        <p className="mt-1 text-sm text-muted-foreground">
          Pick the one to keep. Its follow and notify settings stay; the others' tracks,
          owned albums and releases move onto it, and then they're deleted.
        </p>

        {loading ? (
          <p className="mt-3 text-sm text-muted-foreground">Loading...</p>
        ) : (
          <>
            <RadioGroup
              value={keepId}
              onValueChange={(v) => {
                setKeepId(v);
                setName(rows.find((a) => String(a.id) === v)?.name ?? name);
              }}
              className="mt-3 gap-2"
            >
              {rows.map((a) => (
                <label key={a.id} className="flex cursor-pointer items-start gap-2 text-sm">
                  <RadioGroupItem value={String(a.id)} className="mt-0.5" />
                  <span className="flex min-w-0 flex-col">
                    <span className="font-medium break-words">{a.name}</span>
                    <span className="text-xs text-muted-foreground">{describe(a)}</span>
                  </span>
                </label>
              ))}
            </RadioGroup>

            {names.length > 1 && (
              <div className="mt-4 flex flex-wrap items-center gap-2 text-sm">
                <span>Name it</span>
                <Select value={name} onValueChange={setName}>
                  <SelectTrigger className="min-w-[14rem] max-w-full" aria-label="Name for the merged artist">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {names.map((n) => (
                      <SelectItem key={n} value={n}>{n}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}

            {rows.length < ids.length && (
              <p className="mt-3 text-sm text-muted-foreground">
                {ids.length - rows.length} of the selected artists couldn't be loaded and will be left alone.
              </p>
            )}
            {kept && merged && (
              <p className="mt-3 text-sm">
                {merged} will be merged into “{kept.name}”. This cannot be undone.
              </p>
            )}
          </>
        )}

        <div className="mt-4 flex flex-wrap justify-end gap-2">
          <Button variant="outline" disabled={busy} onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button disabled={busy || loading || !kept || rows.length < 2} onClick={merge}>
            {busy ? "Merging..." : `Merge into ${name || "..."}`}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
