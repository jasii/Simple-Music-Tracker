import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { LuChevronDown, LuChevronUp, LuRotateCw } from "react-icons/lu";
import { api } from "../../api";
import type { PluginInfo } from "../../types";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "../../components/ui/select";
import { Progress } from "../../components/ui/progress";
import { Separator } from "../../components/ui/separator";
import { Skeleton } from "../../components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "../../components/ui/table";
import { ServiceIcon } from "../../components/ServiceIcon";
import {
  FoldedCard,
  GroupHeading,
  Nested,
  Hint,
  isSaved,
  Label,
  LearnMore,
  PluginList,
  Secret,
  Section,
  SubHeading,
  Legend,
  usePluginTest,
} from "./shared";
import type { SettingsProps } from "./shared";
import { reason, toastError } from "../../lib/toastError";

// What the library is missing, and a button that goes and gets it. Browsing
// fills this in as a side effect, so the gaps are whatever was never opened --
// which on a big library is most of it.
function MetadataGaps() {
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const { data, isLoading } = useQuery({
    queryKey: ["metadataGaps"],
    queryFn: () => api.metadataGaps(),
  });
  // Only polls while a fill is running, then stops on its own.
  const { data: live } = useQuery({
    queryKey: ["metadataFill"],
    queryFn: () => api.metadataFillStatus(),
    refetchInterval: (query) => (query.state.data?.running ? 1500 : false),
    initialData: data?.state,
  });
  const running = !!live?.running;

  // A finished run leaves stale counts on screen; refresh them once.
  const wasRunning = useRef(false);
  useEffect(() => {
    if (wasRunning.current && !running) qc.invalidateQueries({ queryKey: ["metadataGaps"] });
    wasRunning.current = running;
  }, [running, qc]);

  async function fill() {
    setBusy(true);
    try {
      await api.metadataFill();
    } catch (err) {
      toastError(err, "Couldn't start filling");
    } finally {
      await qc.invalidateQueries({ queryKey: ["metadataFill"] });
      setBusy(false);
    }
  }

  if (isLoading) {
    return <Skeleton className="mt-3 h-[9rem] w-full rounded-md" />;
  }

  const kinds = data?.kinds ?? [];
  const nothingToDo = kinds.every((k) => k.missing === 0 && (k.broken ?? 0) === 0);

  return (
    <>
      <Hint
        more={
          <>
            Counted across the {data?.followed ?? 0} artists you follow. "Doesn't
            load" is a photo whose link is stored but serves nothing - an image host
            that goes down takes hundreds at once, and the row still looks filled in.
            Filling asks the sources above for whatever is blank or broken, downloads
            each answer before storing it, and leaves everything else alone,
            including the {data?.locked_images ?? 0} photos you chose by hand.
          </>
        }
      >
        What's blank or broken across the {data?.followed ?? 0} artists you follow.
      </Hint>

      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Field</TableHead>
            <TableHead className="w-[5rem] text-right">Blank</TableHead>
            <TableHead className="w-[8rem] text-right">Doesn't load</TableHead>
            <TableHead>For example</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {kinds.map((kind) => {
            const broken = kind.broken ?? 0;
            return (
              <TableRow key={kind.key}>
                <TableCell>{kind.label}</TableCell>
                <TableCell className="text-right font-medium">{kind.missing}</TableCell>
                <TableCell className="text-right font-medium">
                  {kind.key === "images" ? broken : ""}
                </TableCell>
                <TableCell className="text-sm text-muted-foreground">
                  {kind.missing === 0 && broken === 0
                    ? "nothing missing"
                    : kind.examples.join(", ")}
                </TableCell>
              </TableRow>
            );
          })}
        </TableBody>
      </Table>

      {running && (
        <div className="mt-3">
          <Progress value={live.total ? (live.done / live.total) * 100 : 0} />
          <p className="mt-1 text-sm text-muted-foreground">
            {live.done} of {live.total} artists · {live.images} photos,{" "}
            {live.bios} biographies, {live.genres} genre tags so far
            {live.cancelling ? " · stopping..." : ""}
          </p>
        </div>
      )}
      {!running && live?.message && (
        <p className="mt-2 text-sm text-muted-foreground">{live.message}</p>
      )}

      <Separator className="mt-4" />
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button size="sm" disabled={busy || running || nothingToDo} onClick={fill}>
          {running ? "Filling..." : "Fill what's missing"}
        </Button>
        {running && (
          <Button size="sm" variant="outline" onClick={() => void api.metadataFillCancel().catch((err) => toastError(err, "Couldn't stop filling"))}>
            Stop
          </Button>
        )}
        <Button
          size="sm"
          variant="outline"
          disabled={running}
          onClick={() => qc.invalidateQueries({ queryKey: ["metadataGaps"] })}
        >
          <LuRotateCw aria-hidden /> Check again
        </Button>
      </div>
      <LearnMore>
        One lookup per artist, paced by each source - a few thousand artists
        takes minutes. Safe to leave running. Whatever it can't settle is
        listed artist by artist on the Artists page, where you can pick a
        picture by hand.
      </LearnMore>
    </>
  );
}

// One ordered list per metadata field. Reordering is two buttons rather than
// drag-and-drop: these lists are three or four rows long and a keyboard user
// can work them.
function MetadataOrder() {
  const qc = useQueryClient();
  const { data, isLoading } = useQuery({
    queryKey: ["metadataOrder"],
    queryFn: () => api.metadataOrder(),
  });
  const [busy, setBusy] = useState("");

  const byKey = useMemo(() => {
    const out: Record<string, PluginInfo> = {};
    for (const p of data?.plugins ?? []) out[p.key] = p;
    return out;
  }, [data]);

  // A source you haven't set up can't answer anything, so it isn't listed --
  // but it keeps its place in the stored order, so setting it up later puts it
  // back where it was rather than at the bottom.
  const usable = (key: string) => byKey[key]?.configured !== false;
  const hiddenCount = useMemo(() => {
    const keys = new Set<string>();
    for (const field of data?.fields ?? []) {
      for (const key of field.order) if (!usable(key)) keys.add(key);
    }
    return keys.size;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, byKey]);

  async function move(capability: string, full: string[], from: number, to: number) {
    const shown = full.filter(usable);
    if (to < 0 || to >= shown.length) return;
    const reordered = shown.slice();
    const [row] = reordered.splice(from, 1);
    reordered.splice(to, 0, row!);
    // Put the reordered visible sources back into their own slots, leaving the
    // hidden ones exactly where they sit.
    let i = 0;
    const next = full.map((key) => (usable(key) ? reordered[i++]! : key));
    setBusy(capability);
    try {
      await api.setMetadataOrder(capability, next);
      await qc.invalidateQueries({ queryKey: ["metadataOrder"] });
    } catch (err) {
      toastError(err, "Couldn't save the order");
    } finally {
      setBusy("");
    }
  }

  if (isLoading) {
    return (
      <div className="mt-3 grid gap-4 md:grid-cols-2">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="h-[8.5rem] w-full rounded-md" />
        ))}
      </div>
    );
  }

  const fields = (data?.fields ?? []).map((field) => ({
    ...field,
    shown: field.order.filter(usable),
  }));
  // A field nothing can answer is not a choice, so the whole card goes.
  const answerable = fields.filter((field) => field.shown.length > 0);

  const groups = (data?.groups ?? []).map((group) => ({
    ...group,
    fields: answerable.filter((field) => field.group === group.key),
  })).filter((group) => group.fields.length > 0);

  return (
    <>
    {answerable.length === 0 && (
      <p className="mt-3 text-sm text-muted-foreground">
        Nothing is set up to look anything up yet. Switch on a source below.
      </p>
    )}
    {groups.map((group, index) => (
      <section key={group.key}>
        <Separator className={index === 0 ? "mt-4 mb-3" : "mt-6 mb-3"} />
        <div className="mb-3 flex flex-wrap items-baseline gap-x-2">
          <h3 className="font-semibold">{group.label}</h3>
          <span className="text-xs text-muted-foreground">{group.description}</span>
        </div>
        <div className="grid gap-4 md:grid-cols-2">
          {group.fields.map((field) => (
        <div key={field.key} className="rounded-md border p-3">
          <div className="flex items-baseline justify-between gap-2">
            <h4 className="font-medium">{field.label}</h4>
            {field.shown.length > 1 && (
              <span className="text-xs uppercase tracking-wide text-muted-foreground">
                asked in order
              </span>
            )}
          </div>
          <p className="mt-0.5 text-xs text-muted-foreground">{field.description}</p>
          <Separator className="my-2" />
          <ol className="flex flex-col gap-1">
            {field.shown.map((key, index) => {
              const plugin = byKey[key];
              return (
                <li
                  key={key}
                  className="flex items-center gap-2 rounded border bg-muted/30 px-2 py-1 text-sm"
                >
                  {field.shown.length > 1 && (
                    <span className="w-4 text-right text-xs text-muted-foreground">
                      {index + 1}
                    </span>
                  )}
                  <ServiceIcon name={plugin?.icon} size={14} />
                  <span>{plugin?.label ?? key}</span>
                  {field.shown.length > 1 && (
                    <span className="ml-auto flex gap-1">
                      <Button
                        size="icon-xs"
                        variant="ghost"
                        title="Ask this source earlier"
                        aria-label={`Ask ${plugin?.label ?? key} earlier`}
                        disabled={index === 0 || busy === field.key}
                        onClick={() => move(field.key, field.order, index, index - 1)}
                      >
                        <LuChevronUp aria-hidden />
                      </Button>
                      <Button
                        size="icon-xs"
                        variant="ghost"
                        title="Ask this source later"
                        aria-label={`Ask ${plugin?.label ?? key} later`}
                        disabled={index === field.shown.length - 1 || busy === field.key}
                        onClick={() => move(field.key, field.order, index, index + 1)}
                      >
                        <LuChevronDown aria-hidden />
                      </Button>
                    </span>
                  )}
                </li>
              );
            })}
          </ol>
            </div>
          ))}
        </div>
      </section>
    ))}
    {hiddenCount > 0 && (
      <p className="mt-2 text-xs text-muted-foreground">
        {hiddenCount} {hiddenCount === 1 ? "source is" : "sources are"} hidden
        because {hiddenCount === 1 ? "it isn't" : "they aren't"} set up or
        switched on. They keep their place in the order and reappear as soon as
        they work.
      </p>
    )}
    </>
  );
}

// The Last.fm key and username, with their tests. Also the setup wizard's
// Last.fm step.
export function LastfmFields({ get, set, flush }: SettingsProps) {
  const [keyResult, setKeyResult] = useState("");
  const [userResult, setUserResult] = useState("");
  const [lbResult, setLbResult] = useState("");

  function testApiKey() {
    setKeyResult("Checking...");
    flush()
      .then(() => api.healthLastfmKey())
      .then((r) => setKeyResult((r.ok ? "OK - " : "Failed - ") + (r.message || "")))
      .catch((err) => setKeyResult(`Check failed. ${reason(err)}`));
  }
  function testListenbrainzUser() {
    setLbResult("Checking...");
    flush()
      .then(() => api.healthListenbrainzUser())
      .then((r) => setLbResult((r.ok ? "OK - " : "Failed - ") + (r.message || "")))
      .catch((err) => setLbResult(`Check failed. ${reason(err)}`));
  }
  function testLastfmUser() {
    setUserResult("Checking...");
    flush()
      .then(() => api.healthLastfmUser())
      .then((r) => setUserResult((r.ok ? "OK - " : "Failed - ") + (r.message || "")))
      .catch((err) => setUserResult(`Check failed. ${reason(err)}`));
  }

  return (
    <>
      <Label htmlFor="listenbrainz_username">ListenBrainz username</Label>
      <Input id="listenbrainz_username" value={get("listenbrainz_username")} onChange={(e) => set("listenbrainz_username", e.target.value, { commit: "blur" })} />
      <Hint>
        Adds a Discover tab of the artists you actually play, with the ones
        missing from your library called out. No key needed. Coming from
        Last.fm? ListenBrainz can import your history at listenbrainz.org/settings/import/.{" "}
        <Button size="xs" variant="outline" onClick={testListenbrainzUser}>Test user</Button>{" "}
        <span className="text-muted-foreground">{lbResult}</span>
      </Hint>

      <Label htmlFor="discover_source">Discover reads your plays from</Label>
      <Select value={get("discover_source") || "auto"} onValueChange={(v) => set("discover_source", v === "auto" ? "" : v)}>
        <SelectTrigger id="discover_source" className="w-auto"><SelectValue /></SelectTrigger>
        <SelectContent>
          <SelectItem value="auto">Whichever username is set</SelectItem>
          <SelectItem value="listenbrainz">ListenBrainz</SelectItem>
          <SelectItem value="lastfm">Last.fm (needs Pro)</SelectItem>
        </SelectContent>
      </Select>

      <Label htmlFor="lastfm_api_key">Last.fm API key</Label>
      <Secret id="lastfm_api_key" value={get("lastfm_api_key")} onChange={(v) => set("lastfm_api_key", v, { commit: "blur" })} saved={isSaved(get, "lastfm_api_key")} />
      <Hint>
        Used for artist bios and images. Get one at last.fm/api.{" "}
        <Button size="xs" variant="outline" onClick={testApiKey}>Test key</Button>{" "}
        <span className="text-muted-foreground">{keyResult}</span>
      </Hint>
      {String(get("lastfm_pro_required")) === "true" && (
        <Hint>
          Your Last.fm key works, but Last.fm now needs a Pro subscription on the
          key owner's account for lookups. Last.fm lookups are paused.
        </Hint>
      )}

      <Label htmlFor="lastfm_username">Last.fm username</Label>
      <Secret id="lastfm_username" value={get("lastfm_username")} onChange={(v) => set("lastfm_username", v, { commit: "blur" })} />
      <Hint>
        Optional, and only used when Discover reads from Last.fm.{" "}
        <Button size="xs" variant="outline" onClick={testLastfmUser}>Test user</Button>{" "}
        <span className="text-muted-foreground">{userResult}</span>
      </Hint>
    </>
  );
}

// Credentials the metadata sources borrow: Last.fm and MusicBrainz.
function Accounts({ get, set, flush }: SettingsProps) {
  return (
    <FoldedCard title="Keys & accounts">
      <SubHeading first note="Your plays for Discover; Last.fm also gives bios, tags and similar artists (needs Pro).">
        ListenBrainz and Last.fm
      </SubHeading>
      <LastfmFields get={get} set={set} flush={flush} />

      <SubHeading note="The release data everything else hangs off.">
        MusicBrainz
      </SubHeading>
      <Label htmlFor="musicbrainz_contact">MusicBrainz contact (email or URL)</Label>
      <Secret id="musicbrainz_contact" value={get("musicbrainz_contact")} onChange={(v) => set("musicbrainz_contact", v, { commit: "blur" })} />
      <Hint>Sent in the MusicBrainz User-Agent, as their API etiquette requests.</Hint>

      <Label htmlFor="musicbrainz_rate_limit_ms">MusicBrainz rate limit (ms between requests)</Label>
      <Input id="musicbrainz_rate_limit_ms" type="number" min={1000} step={100} value={get("musicbrainz_rate_limit_ms")} onChange={(e) => set("musicbrainz_rate_limit_ms", e.target.value)} />
      <Hint>Minimum gap between MusicBrainz calls. Kept at 1000ms or more.</Hint>
    </FoldedCard>
  );
}

// Everything about where information on artists and releases comes from: the
// order sources are asked in, what's still missing, and the sources and
// accounts themselves.
export function MetadataGroup({ get, set, flush }: SettingsProps) {
  const { results, test } = usePluginTest(flush);
  return (
    <>
      <GroupHeading>Metadata</GroupHeading>
      <Nested>
      <Section>
        <Legend>Where information comes from</Legend>
        <Hint
          more={
            <>
              MusicBrainz decides what a release is; these sources fill in
              everything around it. Each field below is answered by the first
              source in its list that has an answer, so put the one you trust at
              the top. A new service only needs a plugin file under
              app/plugins/metadata to appear here.
            </>
          }
        >
          Each field is answered by the first source in its list that has an answer.
        </Hint>
        <MetadataOrder />
      </Section>

      <Section>
        <Legend>Find missing metadata</Legend>
        <MetadataGaps />
      </Section>

      {/* The sources themselves: keys, toggles and tests. Folded away,
          because ordering them is the daily job and setting them up is
          something you do once. */}
      <FoldedCard title="Set up the sources">
        <PluginList
          kind="metadata"
          hint="Switching a source off takes it out of every list."
          more="Every source the lists above can draw on. The tags under each name are the fields it can answer."
          get={get}
          set={set}
          testResult={results}
          onTest={test}
        />
      </FoldedCard>

      <Accounts get={get} set={set} flush={flush} />
      </Nested>
    </>
  );
}
