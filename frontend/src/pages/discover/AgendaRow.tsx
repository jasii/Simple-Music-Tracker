import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link as RouterLink } from "react-router";
import { LuBookmark, LuBookmarkCheck, LuCheck, LuEllipsis, LuEyeOff, LuLoaderCircle, LuPause, LuPlay, LuUserX } from "react-icons/lu";
import { AlbumArt } from "../../components/AlbumArt";
import { ArtistLink, linkArtistNames } from "../../components/ArtistLink";
import type { DiscoverItem } from "../../types";
import type { Starting } from "../../lib/listPlay";
import { FollowControl } from "../../components/FollowControl";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "../../components/ui/dropdown-menu";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "../../components/ui/alert-dialog";
import { Badge } from "../../components/ui/badge";
import { Button } from "../../components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "../../components/ui/tooltip";
import { formatDate, relativeDays, useReleaseLinks } from "../../lib/format";
import { releaseDate, datePrecision } from "../../lib/dates";
import { GENRES_SHOWN, albumHref, genreKey, genreLabel, itemSources, scoreClass, srcDot } from "../../lib/discover";
import { queuedSimilarInfo } from "./SimilarArtists";
import { scrollBehavior } from "../../lib/scrollRoot";
import { useSeen } from "./hooks";
import { cn } from "../../lib/utils";

export function AgendaRow({
  r,
  hidden,
  onFollow,
  onUnfollow,
  onNotify,
  onIgnore,
  onSave,
  onUnheard,
  onGenre,
  onPlay,
  starting,
  active,
  playing,
  isNew,
  showDate,
  showReasons,
}: {
  r: DiscoverItem;
  hidden: Set<string>;
  onFollow: (a: string) => Promise<void>;
  onUnfollow: (a: string) => Promise<void>;
  onNotify: (a: string, on: boolean) => Promise<void>;
  onIgnore: (a: string, album?: string) => Promise<void>;
  onSave: (r: DiscoverItem) => Promise<unknown>;
  onUnheard: (r: DiscoverItem) => void;
  onGenre: (g: string) => void;
  onPlay: (r: DiscoverItem) => void;
  starting: Starting | null;
  active: boolean;
  playing: boolean;
  isNew: boolean;
  showDate: boolean;
  showReasons: boolean;
}) {
  const href = albumHref(r);
  const [rowRef, seen] = useSeen<HTMLDivElement>();
  // Walking down the list moves the mark out of view: follow it. Only when
  // it arrives, not when the page opens on a row that was already playing.
  const wasActive = useRef(active);
  useEffect(() => {
    if (active && !wasActive.current) {
      rowRef.current?.scrollIntoView({ block: "nearest", behavior: scrollBehavior() });
    }
    wasActive.current = active;
  }, [active, rowRef]);
  // The artist's own tags. The feed carries them when they're known; else
  // they're looked up once the row nears the screen (one lookup at a time,
  // shared with Similar Artists, cached for a week).
  const known = r.artist_genres ?? [];
  const { data: info } = useQuery({
    queryKey: ["similarInfo", (r.artist || "").toLowerCase()],
    queryFn: () => queuedSimilarInfo(r.artist!),
    enabled: seen && !!r.artist && !known.length,
    staleTime: Infinity,
  });
  // Shown once each: "Singer-Songwriter" and "singer/songwriter" are one tag.
  const seenTags = new Set<string>();
  const fresh = (g: string) => {
    const key = genreKey(g);
    if (!key || seenTags.has(key)) return false;
    seenTags.add(key);
    return true;
  };
  const artistGenres = (known.length ? known : info?.genres ?? []).map(genreLabel).filter(fresh).slice(0, 6);
  const releaseGenres = (r.genres ?? []).map(genreLabel).filter(fresh);
  const [allGenres, setAllGenres] = useState(false);
  const genreRoom = allGenres ? Infinity : GENRES_SHOWN;
  const shownArtistGenres = artistGenres.slice(0, genreRoom);
  const shownReleaseGenres = releaseGenres.slice(0, Math.max(0, genreRoom - shownArtistGenres.length));
  const moreGenres = artistGenres.length + releaseGenres.length - shownArtistGenres.length - shownReleaseGenres.length;
  const links = useReleaseLinks(r.artist || "", r.album || "", r.mbid);
  const [busy, setBusy] = useState(false);
  const [bellBusy, setBellBusy] = useState(false);
  const [hideBusy, setHideBusy] = useState(false);
  const [saveBusy, setSaveBusy] = useState(false);
  // Which ignore the confirmation dialog is asking about.
  const [confirm, setConfirm] = useState<"release" | "artist" | null>(null);
  function toggleFollow() {
    if (!r.artist) return;
    setBusy(true);
    (r.following ? onUnfollow(r.artist) : onFollow(r.artist)).finally(() => setBusy(false));
  }
  function toggleNotify() {
    if (!r.artist) return;
    setBellBusy(true);
    onNotify(r.artist, !r.notify).finally(() => setBellBusy(false));
  }
  function runIgnore(album?: string) {
    if (!r.artist) return;
    setHideBusy(true);
    onIgnore(r.artist, album).finally(() => setHideBusy(false));
  }
  function toggleSave() {
    setSaveBusy(true);
    onSave(r).finally(() => setSaveBusy(false));
  }
  const playLabel = active && playing ? "Pause" : active ? "Resume" : "Play this release";
  const reasons = showReasons ? (r.reasons ?? []).slice(0, 3) : [];
  return (
    <div
      ref={rowRef}
      className={
        "relative -mx-2 flex scroll-mt-20 scroll-mb-36 items-start gap-3 sm:items-center rounded-lg px-2 py-2.5 transition-colors" +
        (active ? " bg-brand-muted" : "")
      }
    >
      {active && <span aria-hidden className="absolute inset-y-2 left-0 w-0.5 rounded-full bg-brand" />}
      <div className={"relative flex-none [--art:--spacing(18)] sm:[--art:150px]" + (r.heard && !active ? " opacity-60" : "")}>
        <AlbumArt src={r.image} boxSize="var(--art)" rounded="md" />
        {r.artist && (
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                size="icon-sm"
                variant={active ? "default" : "secondary"}
                aria-label={playLabel}
                disabled={!!starting}
                onClick={() => onPlay(r)}
                className="absolute right-1 bottom-1 rounded-full sm:right-1.5 sm:bottom-1.5"
              >
                {starting ? (
                  <LuLoaderCircle className="animate-spin" />
                ) : active && playing ? (
                  <LuPause />
                ) : (
                  <LuPlay />
                )}
              </Button>
            </TooltipTrigger>
            <TooltipContent>{playLabel}</TooltipContent>
          </Tooltip>
        )}
      </div>
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 font-semibold">
          {href ? (
            <RouterLink to={href} className="inline-block hover:underline pointer-coarse:py-1">{r.album}</RouterLink>
          ) : r.album_url ? (
            <a href={r.album_url} target="_blank" rel="noopener" className="inline-block hover:underline pointer-coarse:py-1">{r.album}</a>
          ) : (
            r.album
          )}
          {/* On the playing row's blue tint the badge needs a plain fill to stay readable. */}
          {isNew && (
            <Badge className={(active ? "bg-background" : "bg-brand-muted") + " font-medium text-brand"}>New</Badge>
          )}
          {r.heard && (
            <Tooltip>
              <TooltipTrigger asChild>
                {/* A quiet mark, not a badge: it's a status you can undo. */}
                <button
                  type="button"
                  className="inline-flex min-h-6 items-center gap-1 text-xs font-normal pointer-coarse:min-h-8 text-muted-foreground hover:text-foreground"
                  aria-label="Heard. Mark as unheard"
                  onClick={() => onUnheard(r)}
                >
                  <LuCheck aria-hidden className="size-3.5" />
                  Heard
                </button>
              </TooltipTrigger>
              <TooltipContent>You've played this. Click to mark it unheard.</TooltipContent>
            </Tooltip>
          )}
        </p>
        <div>
          {/* Always our own artist page, even for an artist we don't have yet:
              opening one creates them and scrapes their details. Their Last.fm
              page is linked from there. */}
          <ArtistLink name={r.artist} artistId={r.artist_id} className="inline-flex min-h-6 items-center hover:underline pointer-coarse:min-h-8" />
        </div>
        {showDate && (
          <p className="text-sm text-muted-foreground">
            {formatDate(releaseDate(r))}
            {r.normalized_date && datePrecision(r) === "day"
              ? ` · ${relativeDays(Math.round((new Date(r.normalized_date + "T00:00:00").getTime() - new Date().setHours(0, 0, 0, 0)) / 86400000))}`
              : ""}
          </p>
        )}
        {reasons.length > 0 && (
          <p className="text-sm text-primary/80">{reasons.join(" · ")}</p>
        )}
        {r.context && (
          <p className="text-sm text-muted-foreground">
            {linkArtistNames(r.context, r.context_artists)}
          </p>
        )}
        {(artistGenres.length > 0 || releaseGenres.length > 0) && (
          <div className="mt-1 flex flex-wrap items-center gap-1.5">
            {/* The artist's genres filled, the release's own outlined. Click
                one to filter the list to it. Three show; the rest wait
                behind "+N" so a row of tags doesn't outweigh the record. */}
            {shownArtistGenres.map((g) => (
              <Badge key={"a:" + g} asChild variant="secondary" className="min-h-6 cursor-pointer capitalize pointer-coarse:min-h-8">
                <button type="button" title={`${r.artist}: ${g}. Click to show only ${g}.`} onClick={() => onGenre(g)}>
                  {g}
                </button>
              </Badge>
            ))}
            {shownReleaseGenres.map((g) => (
              <Badge key={"r:" + g} asChild variant="outline" className="min-h-6 cursor-pointer capitalize text-muted-foreground pointer-coarse:min-h-8">
                <button type="button" title={`This release: ${g}. Click to show only ${g}.`} onClick={() => onGenre(g)}>
                  {g}
                </button>
              </Badge>
            ))}
            {moreGenres > 0 && (
              <button
                type="button"
                className="min-h-6 min-w-6 text-xs text-muted-foreground hover:text-foreground pointer-coarse:min-h-8 pointer-coarse:min-w-8"
                aria-label={`Show ${moreGenres} more genres`}
                title={[...artistGenres, ...releaseGenres].slice(GENRES_SHOWN).join(", ")}
                onClick={() => setAllGenres(true)}
              >
                +{moreGenres}
              </button>
            )}
          </div>
        )}
        <div className="mt-1.5 flex flex-wrap gap-1.5">
          {r.score != null && (
            <Badge asChild variant="secondary" className={cn("min-h-6 pointer-coarse:min-h-8", scoreClass(r.score), active && "bg-background")}>
              <a href={r.score_url || undefined} target="_blank" rel="noopener noreferrer" title="Metacritic critic score" aria-label={`Metascore ${r.score} out of 100`}>
                Metascore {r.score}
              </a>
            </Badge>
          )}
          {/* Where it was found: a footnote, so plain text with the source's
              colour as a dot rather than a saturated chip. */}
          {itemSources(r).filter((s) => !hidden.has(s.key as string)).map((s) => {
            const url = s.url || (s.key === r.source ? r.album_url : null);
            const body = (
              <>
                <span aria-hidden className={"size-1.5 rounded-full " + srcDot(s.key as string)} />
                {s.label}
              </>
            );
            const cls = "inline-flex min-h-6 items-center gap-1.5 text-xs text-muted-foreground pointer-coarse:min-h-8";
            return url ? (
              <a key={s.key} href={url} target="_blank" rel="noopener noreferrer" className={cls + " hover:text-foreground hover:underline"}>
                {body}
              </a>
            ) : (
              <span key={s.key} className={cls}>{body}</span>
            );
          })}
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          {r.artist && (
            <FollowControl
              name={r.artist}
              following={!!r.following}
              notifying={!!r.notify}
              busy={busy}
              notifyBusy={bellBusy}
              onToggleFollow={toggleFollow}
              onToggleNotify={toggleNotify}
            />
          )}
          {r.artist && (
            <DropdownMenu>
              <Tooltip>
                <TooltipTrigger asChild>
                  <DropdownMenuTrigger asChild>
                    <Button
                      aria-label={`More actions for ${r.album || r.artist}`}
                      size="icon-xs"
                      variant="ghost"
                      className="text-muted-foreground pointer-coarse:size-9"
                    >
                      <LuEllipsis />
                    </Button>
                  </DropdownMenuTrigger>
                </TooltipTrigger>
                <TooltipContent>More actions</TooltipContent>
              </Tooltip>
              <DropdownMenuContent className="w-60">
                {r.album && links.length > 0 && (
                  <>
                    <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">Open on</DropdownMenuLabel>
                    {links.map((l) => (
                      <DropdownMenuItem key={l.key} asChild>
                        <a href={l.href} target="_blank" rel="noopener noreferrer">
                          {l.icon}
                          {l.label}
                        </a>
                      </DropdownMenuItem>
                    ))}
                    <DropdownMenuSeparator />
                  </>
                )}
                {r.album && (
                  <DropdownMenuItem disabled={saveBusy} onSelect={toggleSave}>
                    {r.saved ? <LuBookmarkCheck /> : <LuBookmark />}
                    {r.saved ? "Remove from Wanted" : "Want"}
                  </DropdownMenuItem>
                )}
                {r.album && <DropdownMenuSeparator />}
                {r.album && (
                  <DropdownMenuItem disabled={hideBusy} onSelect={() => setConfirm("release")}>
                    <LuEyeOff />
                    Ignore this release
                  </DropdownMenuItem>
                )}
                <DropdownMenuItem disabled={hideBusy} onSelect={() => setConfirm("artist")}>
                  <LuUserX />
                  Ignore this artist
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          )}
          {starting && (
            <span className="text-xs text-muted-foreground">
              finding audio{starting.total ? ` ${starting.done}/${starting.total}` : ""}...
            </span>
          )}
        </div>
      </div>
      <AlertDialog open={confirm !== null} onOpenChange={(o) => { if (!o) setConfirm(null); }}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {confirm === "release" ? "Ignore this release?" : "Ignore this artist?"}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {confirm === "release"
                ? `"${r.album}" by ${r.artist} will never appear on Discover again. You can undo this on the Ignored page.`
                : `Every release by ${r.artist} will be hidden from Discover. You can undo this on the Ignored page.`}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={() => (confirm === "release" ? runIgnore(r.album!) : runIgnore())}>
              Ignore
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
