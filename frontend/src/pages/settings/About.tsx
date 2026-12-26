import { useQuery } from "@tanstack/react-query";
import { api } from "../../api";
import { PageState } from "../../components/PageState";
import { Badge } from "../../components/ui/badge";
import { Separator } from "../../components/ui/separator";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "../../components/ui/table";
import { fmtAgo, fmtBytes, fmtEvery, fmtIn, Hint, Legend, Section } from "./shared";

// Version, paths and what the scheduler is about to do -- the things worth
// having in front of you when something looks wrong.
export function About() {
  const system = useQuery({
    queryKey: ["system"],
    meta: { quietErrors: true }, // shows its own error
    queryFn: () => api.system(),
    refetchInterval: 30_000,
  });

  const { data } = system;
  if (!data) {
    return (
      <Section>
        <PageState query={system} empty={null} errorTitle="Couldn't read system info.">{null}</PageState>
      </Section>
    );
  }

  const rows: [string, React.ReactNode][] = [
    ["Version", data.version],
    ["Database", `${data.database_path} (${fmtBytes(data.database_bytes)})`],
    ["Artwork cache", data.artwork_path],
    ["Music directory", data.music_directory || "not set"],
    ["Platform", data.platform],
    ["Python", data.python],
    ["SQLite", data.sqlite],
    ["Timezone", data.timezone],
    ["Running since", fmtAgo(data.started_at)],
  ];

  return (
    <>
      <Section>
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <Legend>Simple Music Tracker</Legend>
          <Badge variant="secondary">v{data.version}</Badge>
        </div>
        <div className="mb-3 flex flex-wrap gap-4 text-sm">
          <span><strong>{data.counts.artists.toLocaleString()}</strong> artists</span>
          <span><strong>{data.counts.following.toLocaleString()}</strong> followed</span>
          <span>
            <strong>{data.counts.owned_albums.toLocaleString()}</strong> owned albums
            {data.libraries.length > 0 && (
              <> across <strong>{data.libraries.length}</strong>{" "}
                {data.libraries.length === 1 ? "library" : "libraries"}</>
            )}
          </span>
          <span><strong>{data.counts.releases.toLocaleString()}</strong> tracked releases</span>
        </div>
        {data.libraries.length > 0 && (
          <ul className="mb-3 space-y-1 text-sm text-muted-foreground">
            {data.libraries.map((lib) => (
              <li key={lib.key}>
                {lib.label}: {lib.albums.toLocaleString()} albums ·{" "}
                {lib.artists.toLocaleString()} artists
                {lib.tracks ? ` · ${lib.tracks.toLocaleString()} tracks` : ""}
                {lib.last_scanned ? ` · scanned ${fmtAgo(lib.last_scanned)}` : " · never scanned"}
                {lib.scan_interval_hours
                  ? ` · every ${lib.scan_interval_hours >= 24
                      ? `${Math.round(lib.scan_interval_hours / 24)}d`
                      : `${lib.scan_interval_hours}h`}`
                  : " · manual"}
              </li>
            ))}
          </ul>
        )}
        <Separator className="my-3" />
        <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-[12rem_1fr]">
          {rows.map(([label, value]) => (
            <div key={label} className="contents">
              <dt className="text-muted-foreground">{label}</dt>
              <dd className="break-all font-mono text-xs sm:text-sm">{value}</dd>
            </div>
          ))}
        </dl>
        <Separator className="my-3" />
        <div className="flex flex-wrap gap-3 text-sm">
          {Object.entries(data.links).map(([name, url]) => (
            <a key={name} href={url} target="_blank" rel="noopener noreferrer"
               className="capitalize hover:underline">
              {name}
            </a>
          ))}
        </div>
      </Section>

      <Section>
        <Legend>Scheduled tasks</Legend>
        <Hint>
          Background jobs and when they next run. A job switched off in its own
          setting shows as inactive here.
        </Hint>
        <div className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Task</TableHead>
                <TableHead>State</TableHead>
                <TableHead>Interval</TableHead>
                <TableHead>Last run</TableHead>
                <TableHead>Next run</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.tasks.map((t) => (
                <TableRow key={t.key}>
                  <TableCell>{t.label}</TableCell>
                  <TableCell>
                    <Badge variant={t.active ? "secondary" : "outline"}
                           className={t.active ? "" : "text-muted-foreground"}>
                      {t.active ? "Active" : "Inactive"}
                    </Badge>
                  </TableCell>
                  <TableCell className="text-muted-foreground">{fmtEvery(t.interval_seconds)}</TableCell>
                  <TableCell className="text-muted-foreground">{fmtAgo(t.last_run)}</TableCell>
                  <TableCell className="text-muted-foreground">
                    {t.active ? fmtIn(t.next_run) : "-"}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      </Section>
    </>
  );
}
