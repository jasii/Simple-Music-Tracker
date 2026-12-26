import { useState } from "react";
import { LuArrowLeft, LuFlame } from "react-icons/lu";
import { toast } from "sonner";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link as RouterLink, useSearchParams } from "react-router";
import { api } from "../api";
import { AlbumArt } from "../components/AlbumArt";
import { ArtistLink } from "../components/ArtistLink";
import { ArtZoom } from "../components/ArtZoom";
import { FollowControl } from "../components/FollowControl";
import { NotFound, PageState } from "../components/PageState";
import { WantButton } from "../components/Wanted";
import { useBackLink } from "../components/ScrollMemory";
import { PreviewPlayButton, type PreviewTrack } from "../components/PreviewPlayer";
import { AlbumExclusiveSparkles, UniqueSparkle } from "../components/UniqueSparkle";
import type { AlbumDetailResponse, AlbumExtras, AlbumTrack, Subscription } from "../types";
import { ReleaseIcons, formatDate, shortQuality } from "../lib/format";
import { Button } from "../components/ui/button";
import { Badge } from "../components/ui/badge";
import { Progress } from "../components/ui/progress";
import { statusBadge } from "../lib/status";
import { Tooltip, TooltipContent, TooltipTrigger } from "../components/ui/tooltip";
import { usePageTitle } from "../lib/usePageTitle";
import { toastError } from "../lib/toastError";
import { optimistic } from "../lib/optimistic";

// Buttons are 24px high with a mouse, and taller under a finger.
const TOUCH = "max-md:h-8 pointer-coarse:h-9";

// How a Soulseek download's status reads next to the album.
const DOWNLOAD_STATUS: Record<string, string> = {
  searching: "searching",
  downloading: "downloading",
  complete: "downloaded",
  partial: "incomplete",
  failed: "failed",
  cancelled: "cancelled",
};

function fmtDuration(sec?: number | null): string {
  if (!sec) return "";
  const m = Math.floor(sec / 60);
  const s = String(sec % 60).padStart(2, "0");
  return `${m}:${s}`;
}

export default function AlbumDetail() {
  const [params] = useSearchParams();
  const named = !!params.get("artist")?.trim() && !!params.get("title")?.trim();
  return named ? <Album /> : <Unnamed />;
}

function Unnamed() {
  usePageTitle("Album not found");
  return <NotFound title="Album not found" message="This address doesn't name an album."
    backTo="/upcoming" backLabel="Go to Upcoming" />;
}

function Album() {
  const [params] = useSearchParams();
  const qc = useQueryClient();
  const artist = (params.get("artist") || "").trim();
  const title = (params.get("title") || "").trim();
  const mbid = (params.get("mbid") || "").trim();
  const origin = params.get("from");
  const artistIdParam = params.get("artist_id");
  const releaseDate = (params.get("date") || "").trim();
  // Cover URL carried over from the row that was clicked: it's already in the
  // browser/art cache, so the cover paints immediately instead of waiting for
  // the (slow) tracklist lookup to resolve its own image.
  const img = (params.get("img") || "").trim();
  usePageTitle(title || "Album");

  const albumKey = ["album", artist, title, mbid];
  const album = useQuery({
    queryKey: albumKey,
    meta: { quietErrors: true }, // PageState shows it
    queryFn: () => api.album(artist, title, mbid || undefined),
    // The unique-track marks wait on a background pass over the artist's
    // albums the first time; poll until it has finished.
    // Also while a Soulseek download of it is moving, so its progress shows.
    refetchInterval: (q) =>
      q.state.data?.unique_running ||
      ["searching", "downloading"].includes(q.state.data?.download?.status ?? "")
        ? 5000
        : false,
  });
  const { data, refetch } = album;
  // Write-up and tags, gathered from whichever metadata sources answer each
  // of them (Settings > Metadata sets the order). Fetched on its own so the
  // page never waits on a slow source to render.
  const { data: extras } = useQuery({
    queryKey: ["albumExtras", artist, title, mbid],
    queryFn: () => api.albumExtras(artist, title, mbid || undefined),
    enabled: !!artist && !!title,
    staleTime: 5 * 60_000,
  });
  // A configured download client, for the Grab and Get missing buttons.
  const { data: downloaderData } = useQuery({
    queryKey: ["plugins", "downloader"],
    queryFn: () => api.plugins("downloader"),
    staleTime: 5 * 60_000,
  });
  const downloader = (downloaderData?.plugins ?? []).find((p) => p.configured);

  const subscription: Subscription = data?.subscription ?? (data?.following ? "subscribed" : "none");
  const [busy, setBusy] = useState(false);
  async function setSubscription(state: Subscription, previous: Subscription, error: string) {
    const show = (to: Subscription, artistId?: number | null) =>
      qc.setQueryData<AlbumDetailResponse>(albumKey, (d) => d && {
        ...d,
        following: to !== "none",
        subscription: to,
        artist_id: artistId ?? d.artist_id,
      });
    setBusy(true);
    await qc.cancelQueries({ queryKey: albumKey });
    let artistId: number | null = null;
    const ok = await optimistic({
      apply: () => {
        show(state);
        return () => show(previous);
      },
      request: () => api.trackByName(artist, state).then((r) => { artistId = r.id; }),
      error,
    });
    setBusy(false);
    if (!ok) return false;
    show(state, artistId);
    // Everything else that shows who is followed.
    for (const queryKey of [["artists"], ["artist"], ["subscriptions"], ["ignored"], ["upcoming"], ["upcomingReleases"]]) {
      void qc.invalidateQueries({ queryKey });
    }
    return true;
  }
  async function toggleFollow() {
    if (subscription === "none") {
      void setSubscription("subscribed", "none", `Couldn't follow ${artist}`);
      return;
    }
    const was = subscription;
    if (!(await setSubscription("none", was, `Couldn't unfollow ${artist}`))) return;
    toast(`Unfollowed ${artist}`, {
      action: { label: "Undo", onClick: () => void setSubscription(was, "none", `Couldn't follow ${artist} again`) },
    });
  }
  function toggleNotify() {
    const state = subscription === "notify" ? "subscribed" : "notify";
    void setSubscription(state, subscription, `Couldn't change notifications for ${artist}`);
  }

  // Back link mirrors the old album_page logic. Going back to the page you
  // came from is a history back, so it opens where you were scrolled to.
  let fallback = { to: "/upcoming", label: "Upcoming" };
  if (origin === "discover") fallback = { to: "/discover", label: "Discover" };
  else if (origin === "missing") fallback = { to: "/missing", label: "Missing" };
  else if (origin === "upcoming") fallback = { to: "/upcoming", label: "Upcoming" };
  else if (origin === "artist" && artistIdParam && /^\d+$/.test(artistIdParam))
    fallback = { to: `/artist/${artistIdParam}`, label: artist };
  // No "from" (a link in the player, say): back to wherever that was.
  const back = useBackLink(fallback.to, fallback.label, !origin);

  const tracks: AlbumTrack[] = data?.tracks || [];
  // Every quality the library holds this release in, best first (one server
  // may have the FLAC and another the 320). Older responses carried only the
  // best one.
  const ownedFormats: string[] = data?.owned_formats?.length
    ? data.owned_formats
    : data?.owned_format
      ? [data.owned_format]
      : [];
  // Everything plays through the app's own stream route: the full song from a
  // library that has it, else the 30-second sample the catalogues gave us.
  // What each track can be played from, worked out in the background as soon
  // as the page opens: a library copy, a catalogue sample, or the video
  // Last.fm's own player uses. Rows with nothing get no play button.
  const { data: playable } = useQuery({
    queryKey: ["albumPlayable", artist, title, mbid],
    queryFn: () => api.albumPlayable(artist, title, mbid || undefined),
    enabled: tracks.length > 0,
    // Held back while the audio pre-load runs: asked again now and then, so
    // the page carries on by itself once it's done.
    refetchInterval: (q) =>
      q.state.data && !q.state.data.ready ? (q.state.data.paused ? 15000 : 3000) : false,
  });
  const source = (name: string) => playable?.tracks?.[name];
  // The library holds fewer tracks of this than the tracklist has. Decided on
  // the scan's count, not on which rows play: a track a library can't find by
  // name isn't proof it's missing, but a folder of 7 files for a 9-track
  // album is.
  const ownedTracks = data?.owned_tracks ?? 0;
  // Measured against the shortest official edition, so a standard-edition
  // copy isn't short of a bonus track the listed tracklist happens to carry.
  const completeTracks = data?.complete_tracks || tracks.length;
  const short = !!data?.owned && ownedTracks > 0 && completeTracks > ownedTracks;
  // Which ones, once the per-track library check has run.
  const missingNames =
    short && playable?.ready
      ? tracks.filter((t) => source(t.name)?.kind !== "library").map((t) => t.name)
      : [];
  const missingSet = new Set(missingNames);
  const [fetchingMissing, setFetchingMissing] = useState(false);
  function getMissing() {
    setFetchingMissing(true);
    api
      .grabMissing({
        artist,
        title,
        mbid: mbid || undefined,
        // Unknown until the library check finishes: the server works it out.
        tracks: missingNames.length ? missingNames : undefined,
        owned_format: ownedFormats[0],
      })
      .then((r) => {
        toast.success(`${r.client}: ${r.message}`);
        refetch();
      })
      .catch((err) => {
        toastError(err, "Couldn't fetch the missing tracks");
        refetch();
      })
      .finally(() => setFetchingMissing(false));
  }
  const [grabbing, setGrabbing] = useState(false);
  function grabAlbum() {
    setGrabbing(true);
    api
      .grab(artist, title)
      .then((r) => {
        toast.success(`${r.client}: ${r.message}`);
        refetch();
      })
      .catch((err) => {
        toastError(err, "Couldn't grab this album");
        refetch();
      })
      .finally(() => setGrabbing(false));
  }
  const job = data?.download;
  const audioProgress = playable?.progress?.total
    ? Math.round(((playable.progress.done ?? 0) / playable.progress.total) * 100)
    : 0;
  const queue: PreviewTrack[] = tracks.map((t) => {
    const found = source(t.name);
    return {
      title: t.name,
      artist,
      artistId: data?.artist_id,
      album: title,
      url: t.url,
      // Whatever it plays from gets the credit: the server it's on, the
      // catalogue that sampled it, or the video it came out of.
      note: found && found.kind !== "none" ? found.label ?? null : null,
      noteUrl: found?.source_url ?? null,
      noteIcon: found?.icon ?? null,
      image: img || data?.image,
      // What thumbs up/down in the player act on.
      release: { artist, album: title, mbid: mbid || null, date: releaseDate || null, image: img || data?.image },
      // A resolved stream plays straight away; a video is left to the player,
      // which asks for the id (already cached by the pass above).
      src: found?.stream ?? null,
    };
  });

  return (
    <div>
      <p className="mb-3">
        <RouterLink to={back.to} onClick={back.onClick} className="inline-flex min-h-6 items-center gap-1.5 hover:underline max-md:min-h-8">
          <LuArrowLeft aria-hidden />
          {back.label}
        </RouterLink>
      </p>

      <div className="flex flex-wrap items-start gap-4">
        {/* Click the cover for the full-size artwork. */}
        <ArtZoom src={img || data?.image} alt={`${title} cover`}>
          <AlbumArt
            src={img || data?.image}
            boxSize="175px"
            rounded="md"
            resolve={{ artist, title, mbid: mbid || undefined }}
          />
        </ArtZoom>
        <div>
          <h1 className="text-2xl font-bold">{title}</h1>
          {/* Their page here whether or not we have them yet: an unknown name
              is created and scraped on the way. */}
          <ArtistLink name={artist} artistId={data?.artist_id} className="inline-block py-0.5 text-muted-foreground max-md:py-1" />
          {releaseDate && <p className="mt-0.5 text-sm text-muted-foreground">{formatDate(releaseDate)}</p>}
          {(data?.primary_type || ownedFormats.length > 0 || short) && (
            <p className="mt-1 flex flex-wrap items-center gap-1.5">
              {/* What kind of record this is, what marks it as a reissue, a
                  live set or a remix collection rather than a new one -- and
                  the quality you already hold it in, if you hold it. */}
              {data?.primary_type && <Badge variant="secondary">{data.primary_type}</Badge>}
              {(data?.secondary_types ?? []).map((t) => (
                <Badge key={t} variant="outline" className="text-muted-foreground">{t}</Badge>
              ))}
              {short && (
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Badge variant="outline" className={statusBadge("warn")}>
                      {ownedTracks} of {completeTracks} tracks
                    </Badge>
                  </TooltipTrigger>
                  <TooltipContent>
                    The library has fewer tracks of this than MusicBrainz lists
                  </TooltipContent>
                </Tooltip>
              )}
              {ownedFormats.map((fmt) => (
                <Tooltip key={fmt}>
                  <TooltipTrigger asChild>
                    <Badge variant="outline" className={statusBadge("ok")}>
                      {shortQuality(fmt)}
                    </Badge>
                  </TooltipTrigger>
                  <TooltipContent>{`You have this in ${fmt}`}</TooltipContent>
                </Tooltip>
              ))}
            </p>
          )}
          <div className="mt-2 flex flex-wrap items-center gap-2">
            {/* Not until the answer is in: before that "Follow" would be a guess. */}
            {data && (
              <FollowControl
                name={artist}
                following={subscription !== "none"}
                notifying={subscription === "notify"}
                busy={busy}
                notifyBusy={busy}
                onToggleFollow={toggleFollow}
                onToggleNotify={toggleNotify}
              />
            )}
            <WantButton
              className={TOUCH}
              item={{ artist, album: title, mbid: mbid || null, release_date: releaseDate || null, image: img || data?.image }}
            />
            {short && downloader && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    size="xs"
                    className={TOUCH}
                    disabled={fetchingMissing || job?.status === "searching" || job?.status === "downloading"}
                    onClick={getMissing}
                  >
                    {fetchingMissing ? "Looking..." : "Get missing tracks"}
                  </Button>
                </TooltipTrigger>
                <TooltipContent>
                  {missingNames.length
                    ? `Fetch ${missingNames.length} missing track${missingNames.length === 1 ? "" : "s"} from ${downloader.label}`
                    : `Find which tracks the library lacks and fetch just those from ${downloader.label}`}
                </TooltipContent>
              </Tooltip>
            )}
            {!data?.owned && downloader && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    size="xs"
                    className={TOUCH}
                    disabled={grabbing || job?.status === "searching" || job?.status === "downloading"}
                    onClick={grabAlbum}
                  >
                    {grabbing ? "Searching..." : "Grab"}
                  </Button>
                </TooltipTrigger>
                <TooltipContent>{`Search ${downloader.label} for this release and download it`}</TooltipContent>
              </Tooltip>
            )}
          </div>
          {job && (
            <p className="mt-1.5 text-sm text-muted-foreground">
              <RouterLink to="/missing?tab=downloads" className="inline-block py-0.5 hover:underline">
                Soulseek: {DOWNLOAD_STATUS[job.status] ?? job.status}
                {job.total ? ` · ${job.done}/${job.total} files` : ""}
                {job.failed ? ` · ${job.failed} failed` : ""}
              </RouterLink>
            </p>
          )}
          <ReleaseIcons artist={artist} album={title} mbid={mbid || undefined} />
        </div>
      </div>

      <AlbumFacts extras={extras} />

      <div className="mt-6 mb-2 flex flex-wrap items-center gap-3">
        <h2 className="text-xl font-semibold">Tracks</h2>
        {tracks.length > 0 && playable && !playable.ready && !playable.paused && (
          <span className="flex min-w-[12rem] items-center gap-2 text-sm text-muted-foreground">
            <Progress value={audioProgress} className="w-24" aria-label="Finding audio" />
            finding audio {playable.progress?.done ?? 0}/{playable.progress?.total ?? tracks.length}
          </span>
        )}
        {tracks.length > 0 && playable?.paused && (
          <span className="text-sm text-muted-foreground">
            finding audio waits for the pre-load to finish
          </span>
        )}
      </div>
      <PageState
        query={album}
        errorTitle="Couldn't load the tracklist."
        isEmpty={(d) => !d.tracks?.length}
        empty={<p className="text-muted-foreground">Tracklist not available yet.</p>}
      >
        <div className="flex flex-col">
          {tracks.map((t, i) => (
            <div
              key={i}
              className={
                "flex items-center gap-3 border-b py-1.5" +
                (missingSet.has(t.name) ? " text-muted-foreground" : "")
              }
            >
              <span className="w-6 flex-none text-right text-muted-foreground">{i + 1}</span>
              {/* One docked player for the whole app; the server hands back the
                  full song when a library has it, else the sample. */}
              {source(t.name) && source(t.name)!.kind !== "none" ? (
                <PreviewPlayButton queue={queue} index={i} />
              ) : (
                <span className="w-6 flex-none" aria-hidden />
              )}
              <div className="flex min-w-0 flex-1 items-center gap-1.5">
                <span className="truncate">
                  {t.url ? (
                    <a href={t.url} target="_blank" rel="noopener" className="py-1 hover:underline">{t.name}</a>
                  ) : (
                    t.name
                  )}
                </span>
                {missingSet.has(t.name) && (
                  <Badge variant="outline" className={`flex-none ${statusBadge("warn")}`}>
                    missing
                  </Badge>
                )}
                {t.unique && (
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <UniqueSparkle label="Not in your library" />
                    </TooltipTrigger>
                    <TooltipContent>Not in your library</TooltipContent>
                  </Tooltip>
                )}
                {t.album_exclusive && (
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <AlbumExclusiveSparkles label="On no album by this artist" />
                    </TooltipTrigger>
                    <TooltipContent>
                      This song is on no album by this artist
                    </TooltipContent>
                  </Tooltip>
                )}
                {t.hot && (
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <span className="flex-none leading-none">
                        <LuFlame
                          stroke="url(#smtHotFlame)"
                          aria-label="One of this album's most played tracks"
                        />
                      </span>
                    </TooltipTrigger>
                    <TooltipContent>
                      {typeof t.playcount === "number"
                        ? `${t.playcount.toLocaleString()} plays`
                        : "One of this album's most played tracks"}
                    </TooltipContent>
                  </Tooltip>
                )}
              </div>
              {t.duration ? <span className="flex-none text-muted-foreground">{fmtDuration(t.duration)}</span> : null}
            </div>
          ))}
        </div>
      </PageState>
    </div>
  );
}

/**
 * What the metadata sources know about a release beyond its tracklist: the
 * write-up and the genre tags. The write-up says which source it came from,
 * since they disagree and the order is the user's to set.
 */
function AlbumFacts({ extras }: { extras?: AlbumExtras }) {
  const [open, setOpen] = useState(false);
  if (!extras) return null;

  const description = extras.description;
  const tags = extras.tags ?? [];
  if (!description && !tags.length) return null;

  // Long write-ups are folded: the point of the page is the tracklist.
  const long = !!description && description.length > 320;

  return (
    <div className="mt-6 rounded-md border p-3">
      {tags.length > 0 && (
        <p className="flex flex-wrap gap-1">
          {tags.map((tag) => (
            <Badge key={tag} variant="outline" className="text-muted-foreground">
              {tag}
            </Badge>
          ))}
        </p>
      )}

      {description && (
        <div className={tags.length ? "mt-2" : undefined}>
          <p className={long && !open ? "line-clamp-3 text-sm" : "text-sm"}>
            {description}
          </p>
          <p className="mt-1 flex items-center gap-2">
            {long && (
              <Button size="xs" variant="ghost" className={TOUCH} aria-expanded={open} onClick={() => setOpen((v) => !v)}>
                {open ? "Show less" : "Read more"}
              </Button>
            )}
            {extras.sources?.description && (
              <span className="text-xs text-muted-foreground">
                via {extras.sources.description}
              </span>
            )}
          </p>
        </div>
      )}
    </div>
  );
}
