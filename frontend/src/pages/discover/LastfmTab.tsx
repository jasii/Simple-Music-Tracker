import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link as RouterLink } from "react-router";
import { LuEllipsis, LuLoaderCircle, LuPause, LuPlay, LuUserX } from "react-icons/lu";
import { toast } from "sonner";
import { api } from "../../api";
import { AlbumArt } from "../../components/AlbumArt";
import { ArtistLink } from "../../components/ArtistLink";
import type { Artist, LastfmArtist } from "../../types";
import { useRowPlayer, type PlayRow } from "../../lib/listPlay";
import { FollowControl } from "../../components/FollowControl";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "../../components/ui/dropdown-menu";
import { Button } from "../../components/ui/button";
import { Label } from "../../components/ui/label";
import { Separator } from "../../components/ui/separator";
import { Switch } from "../../components/ui/switch";
import { useDrawnRows } from "../../lib/useDrawnRows";
import { queuedSimilarInfo } from "./SimilarArtists";
import { useSeen } from "./hooks";
import { toastError } from "../../lib/toastError";
import { optimistic } from "../../lib/optimistic";
import { PageState } from "../../components/PageState";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "../../components/ui/select";

const PERIODS: [string, string][] = [
  ["overall", "All time"],
  ["12month", "Last year"],
  ["6month", "6 months"],
  ["3month", "3 months"],
  ["1month", "Last month"],
  ["7day", "Last week"],
];

// The artists the user actually plays, from their ListenBrainz or Last.fm listens. The point
// of the tab is the gap: what they listen to constantly and don't own.
export function Scrobbles() {
  const qc = useQueryClient();
  // Ignored just now: hidden before the server list catches up.
  const [justIgnored, setJustIgnored] = useState<Set<string>>(() => new Set());
  const [period, setPeriod] = useState<string>(() => {
    try { return localStorage.getItem("discoverScrobblePeriod") || "overall"; } catch { return "overall"; }
  });
  const [unowned, setUnowned] = useState<boolean>(() => {
    try { return localStorage.getItem("discoverScrobbleUnowned") !== "false"; } catch { return true; }
  });
  const rowPlayer = useRowPlayer();
  // The library's owned / released counts, for the artists you already have:
  // just those columns, not the whole artist list.
  const { data: library } = useQuery({
    queryKey: ["artists", "counts"],
    queryFn: () =>
      api
        .artists({ fields: "monitor_types,disc_albums,disc_eps,disc_singles,owned_albums,owned_eps,owned_singles" })
        .then((d) => d.artists),
    staleTime: 5 * 60_000,
  });
  const libraryById = useMemo(() => new Map((library ?? []).map((x) => [x.id, x])), [library]);
  const top = useQuery({
    queryKey: ["lastfmTop", period, unowned],
    queryFn: () => api.lastfmTopArtists(period, unowned),
    staleTime: 10 * 60_000,
    meta: { quietErrors: true }, // PageState shows it
  });
  const { data, isPending } = top;

  function changePeriod(v: string) {
    setPeriod(v);
    try { localStorage.setItem("discoverScrobblePeriod", v); } catch {}
  }
  function changeUnowned(v: boolean) {
    setUnowned(v);
    try { localStorage.setItem("discoverScrobbleUnowned", String(v)); } catch {}
  }

  const artists = (data?.artists ?? []).filter((a) => !justIgnored.has(a.name.toLowerCase()));
  const playRows: PlayRow[] = artists.map((a) => ({
    key: "lastfm:" + a.name.toLowerCase(),
    artist: a.name,
    artistId: a.artist_id,
    topTracksOnly: true,
  }));
  // Above the early return below: useDrawnRows is a hook. A thousand rows is
  // too many to draw at once.
  const notReady = data?.state === "stats_not_ready";
  const drawn = useDrawnRows(artists.length, `${period}|${unowned}`, -1);
  if (data && !data.configured) {
    return (
      <p className="text-muted-foreground">
        Add your ListenBrainz username in{" "}
        <RouterLink to="/settings" className="hover:underline">Settings</RouterLink>{" "}
        to see the artists you play most, and which of them your library is
        missing.
      </p>
    );
  }
  // Off the list at once, with an Undo. The rule is the same one New Releases
  // uses, so the artist leaves that feed too; it's listed (and removable)
  // under Settings > Discovery.
  function ignore(name: string) {
    const key = name.toLowerCase();
    const restore = () =>
      setJustIgnored((prev) => {
        const next = new Set(prev);
        next.delete(key);
        return next;
      });
    let added: Awaited<ReturnType<typeof api.addDiscoverIgnore>> | undefined;
    void optimistic({
      apply: () => {
        setJustIgnored((prev) => new Set(prev).add(key));
        return restore;
      },
      request: async () => {
        added = await api.addDiscoverIgnore(name);
      },
      error: `Couldn't ignore ${name}`,
    }).then((ok) => {
      if (!ok) return;
      qc.invalidateQueries({ queryKey: ["discoverIgnores"] });
      const rule = added?.ignores.find((i) => !i.album && i.artist.toLowerCase() === key);
      toast(`Ignored ${name}`, {
        action: rule
          ? {
              label: "Undo",
              onClick: () =>
                api.removeDiscoverIgnore(rule.id).then(() => {
                  restore();
                  qc.invalidateQueries({ queryKey: ["discoverIgnores"] });
                  qc.invalidateQueries({ queryKey: ["lastfmTop"] });
                }).catch((err) => toastError(err, `Couldn't restore ${name}`)),
            }
          : undefined,
      });
    });
  }
  if (!data && top.isError) {
    return (
      <PageState query={top} empty={null} errorTitle="Couldn't load your listens.">
        {null}
      </PageState>
    );
  }
  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center gap-2 text-sm">
        <div className="flex min-h-8 items-center gap-2">
          <Switch id="scrobble-unowned" checked={unowned} onCheckedChange={changeUnowned} />
          <Label htmlFor="scrobble-unowned">Only ones I don't own</Label>
        </div>
        <Separator orientation="vertical" className="h-6 max-sm:hidden" />
        <div className="flex flex-wrap gap-1 max-sm:hidden">
          {PERIODS.map(([value, label]) => (
            <Button
              key={value}
              size="xs"
              variant={period === value ? "secondary" : "ghost"}
              aria-pressed={period === value}
              onClick={() => changePeriod(value)}
            >
              {label}
            </Button>
          ))}
        </div>
        {/* Six buttons wrap to two rows on a phone. */}
        <Select value={period} onValueChange={changePeriod}>
          <SelectTrigger size="sm" className="w-auto sm:hidden" aria-label="Period">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {PERIODS.map(([value, label]) => (
              <SelectItem key={value} value={value}>{label}</SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <p className="mb-2 text-sm text-muted-foreground">
        {isPending
          ? "Reading your listens..."
          : notReady
            ? ""
            : `${artists.length} artists${data?.user ? ` from ${data.user}` : ""}`}
        {!notReady && unowned ? ", none of which are in your library" : ""}
      </p>
      <div className="divide-y">
        {artists.slice(0, drawn.count).map((a, i) => {
          const row = playRows[i]!;
          return (
            <ScrobbleRow
              key={a.name}
              a={a}
              owned={a.artist_id != null ? libraryById.get(a.artist_id) : undefined}
              onIgnore={() => ignore(a.name)}
              onPlay={() => rowPlayer.play(row, playRows)}
              starting={rowPlayer.starting?.key === row.key}
              active={rowPlayer.activeKey === row.key}
              playing={rowPlayer.activeKey === row.key && rowPlayer.playing}
            />
          );
        })}
        {drawn.more && <div ref={drawn.sentinel} aria-hidden className="h-px" />}
      </div>
      {notReady && (
        <p className="text-muted-foreground">
          ListenBrainz hasn't calculated your stats for this period yet. It
          does this in the background, so check back later or try another period.
        </p>
      )}
      {data?.state === "unavailable" && (
        <p className="text-muted-foreground">
          Couldn't reach {data.source === "lastfm" ? "Last.fm" : "ListenBrainz"}. Try again in a moment.
        </p>
      )}
      {data?.state === "pro_required" && (
        <p className="text-muted-foreground">
          Last.fm now needs a Pro subscription on the API key's account. Switch
          to ListenBrainz in Settings.
        </p>
      )}
      {!isPending && data?.state === "ok" && !artists.length && (
        <p className="text-muted-foreground">
          Nothing to show for this period{unowned ? " - you own everything you play here." : "."}
        </p>
      )}
    </div>
  );
}

// "Albums 3/10 · EPs 1/4" for an artist you have, the missing part in the
// warning colour and linked to their page, where the gaps are listed.
function OwnedSummary({ artist: x }: { artist: Artist }) {
  const parts = (
    [
      ["Albums", x.owned_albums, x.disc_albums],
      ["EPs", x.owned_eps, x.disc_eps],
      ["Singles", x.owned_singles, x.disc_singles],
    ] as const
  ).filter(([, , total]) => !!total);
  if (!parts.length) return null;
  const missing = parts.reduce((n, [, owned, total]) => n + Math.max((total ?? 0) - (owned ?? 0), 0), 0);
  return (
    <p className="text-sm text-muted-foreground">
      {parts.map(([label, owned, total], i) => (
        <span key={label}>
          {i > 0 && " · "}
          {label} <span className="tabular-nums">{owned ?? 0}/{total}</span>
        </span>
      ))}
      {missing > 0 && (
        <>
          {" · "}
          <RouterLink to={`/artist/${x.id}`} className="text-warning hover:underline">
            {missing} missing
          </RouterLink>
        </>
      )}
    </p>
  );
}

function ScrobbleRow({
  a,
  owned,
  onIgnore,
  onPlay,
  starting,
  active,
  playing,
}: {
  a: LastfmArtist;
  /** The library's own row for this artist, when they're in it. */
  owned?: Artist;
  onIgnore: () => void;
  onPlay: () => void;
  starting: boolean;
  active: boolean;
  playing: boolean;
}) {
  // Last.fm stopped serving artist photos: look one up (the same queued
  // lookup Similar Artists uses) once the row comes near the screen.
  const [rowRef, seen] = useSeen<HTMLDivElement>();
  const { data: info } = useQuery({
    queryKey: ["similarInfo", a.name.toLowerCase()],
    queryFn: () => queuedSimilarInfo(a.name),
    staleTime: Infinity,
    enabled: seen && !a.image_url && !owned?.image_url,
    retry: false,
    meta: { quietErrors: true }, // a row without a picture still reads
  });
  const playLabel = active && playing ? "Pause" : active ? "Resume" : `Play ${a.name}'s top tracks`;
  const [following, setFollowing] = useState(
    a.subscription === "subscribed" || a.subscription === "notify",
  );
  const [busy, setBusy] = useState(false);
  const qc = useQueryClient();
  function toggleFollow() {
    setBusy(true);
    void optimistic({
      apply: () => {
        setFollowing(!following);
        return () => setFollowing(following);
      },
      request: () => api.trackByName(a.name, following ? "none" : "subscribed"),
      error: `Couldn't ${following ? "unfollow" : "follow"} ${a.name}`,
    }).then((ok) => {
      // Read again next time the tab opens, not under the reader now.
      if (ok) qc.invalidateQueries({ queryKey: ["lastfmTop"], refetchType: "none" });
      setBusy(false);
    });
  }
  return (
    <div
      ref={rowRef}
      className={
        "relative -mx-2 flex items-center gap-3 rounded-lg px-2 py-2.5 transition-colors" +
        (active ? " bg-brand-muted" : "")
      }
    >
      {active && <span aria-hidden className="absolute inset-y-2 left-0 w-0.5 rounded-full bg-brand" />}
      <div className="relative flex-none">
        <AlbumArt src={owned?.image_url || a.image_url || info?.image_url} boxSize="64px" rounded="md" />
        <Button
          size="icon-xs"
          variant={active ? "default" : "secondary"}
          aria-label={playLabel}
          title={playLabel}
          disabled={starting}
          onClick={onPlay}
          className="absolute right-1 bottom-1 rounded-full pointer-coarse:size-8"
        >
          {starting ? <LuLoaderCircle className="animate-spin" /> : active && playing ? <LuPause /> : <LuPlay />}
        </Button>
      </div>
      <div className="min-w-0 flex-1">
        <p className="font-semibold">
          <ArtistLink name={a.name} artistId={a.artist_id} className="inline-flex min-h-6 items-center hover:underline pointer-coarse:min-h-8" />
        </p>
        <p className="text-sm text-muted-foreground">
          {a.playcount.toLocaleString()} plays
          {a.owned && !owned ? " · in your library" : ""}
        </p>
        {owned && <OwnedSummary artist={owned} />}
      </div>
      <div className="flex flex-none items-center gap-1">
        <FollowControl name={a.name} following={following} busy={busy} onToggleFollow={toggleFollow} />
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              size="icon-xs"
              variant="ghost"
              className="text-muted-foreground pointer-coarse:size-9"
              aria-label={`More actions for ${a.name}`}
            >
              <LuEllipsis />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem onSelect={onIgnore}>
              <LuUserX />
              Ignore artist
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </div>
  );
}
