import { useEffect, useMemo, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { LuExternalLink, LuPlus, LuTrash2 } from "react-icons/lu";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Tooltip, TooltipContent, TooltipTrigger } from "../../components/ui/tooltip";
import { SearchLinkIcon, searchUrl, useSearchLinks } from "../../lib/format";
import { FieldError, Hint, Legend, Section, useFieldError } from "./shared";
import { isSearchUrl } from "./saver";
import type { SettingsProps } from "./shared";

type SearchSite = { name: string; url: string; icon: string };

function parseSearchSites(raw: string): SearchSite[] {
  try {
    const items = JSON.parse(raw || "[]");
    if (!Array.isArray(items)) return [];
    return items.map((it) => ({
      name: String(it?.name ?? ""),
      url: String(it?.url ?? ""),
      icon: String(it?.icon ?? ""),
    }));
  } catch {
    return [];
  }
}

// Your own search sites (app/plugins/search/custom.py): each shows as an icon
// beside every release's Last.fm / MusicBrainz / YouTube Music links.
export function SearchLinksSection({ get, set }: Pick<SettingsProps, "get" | "set">) {
  const qc = useQueryClient();
  const raw = get("search_custom_sites");
  const sites = useMemo(() => parseSearchSites(raw), [raw]);
  const saved = useSearchLinks();
  const refresh = useRef<ReturnType<typeof setTimeout>>();
  useEffect(() => () => {
    if (refresh.current) clearTimeout(refresh.current);
  }, []);

  const { message } = useFieldError("search_custom_sites");

  // The icons everywhere else follow once the change has been written.
  function refreshIcons() {
    if (refresh.current) clearTimeout(refresh.current);
    refresh.current = setTimeout(() => qc.invalidateQueries({ queryKey: ["searchLinks"] }), 2000);
  }
  function save(next: SearchSite[]) {
    set("search_custom_sites", JSON.stringify(next));
    refreshIcons();
  }
  function change(i: number, field: keyof SearchSite, value: string) {
    const next = sites.map((site, j) => (j === i ? { ...site, [field]: value } : site));
    set("search_custom_sites", JSON.stringify(next), { commit: "blur" });
  }

  return (
    <Section>
      <Legend>Search links</Legend>
      <Hint
        more={
          <>
            Put <code>{"{query}"}</code> where the search words go -- the artist and
            title, e.g.{" "}
            <code>https://example.com/torrents.php?searchstr={"{query}"}</code> --
            or use <code>{"{artist}"}</code> and <code>{"{album}"}</code> on their own.
            Without any, the words are added to the end. The icon is the site's own
            unless you give one.
          </>
        }
      >
        Your own search sites, shown as icons beside the Last.fm, MusicBrainz and
        YouTube Music links on every release.
      </Hint>
      <div className="flex flex-col gap-2" onBlur={refreshIcons}>
        {sites.map((site, i) => {
          const live = saved.find((l) => l.url === site.url.trim());
          const valid = /^https?:\/\//i.test(site.url.trim());
          const wrong = !!message && !!site.url.trim() && !isSearchUrl(site.url);
          return (
            <div key={i} className="flex flex-wrap items-center gap-2">
              <span className="flex size-6 flex-none items-center justify-center">
                {live ? (
                  <SearchLinkIcon link={live} size={20} />
                ) : null}
              </span>
              <Input
                aria-label="Name"
                placeholder="Name"
                value={site.name}
                onChange={(e) => change(i, "name", e.target.value)}
                className="w-32"
              />
              <Input
                aria-label="Search URL"
                aria-invalid={wrong || undefined}
                aria-describedby={wrong ? "search_custom_sites-error" : undefined}
                placeholder="https://example.com/search?q={query}"
                value={site.url}
                onChange={(e) => change(i, "url", e.target.value)}
                className="min-w-[12rem] flex-1 font-mono text-xs"
              />
              <Input
                aria-label="Icon URL (optional)"
                placeholder="Icon URL (optional)"
                value={site.icon}
                onChange={(e) => change(i, "icon", e.target.value)}
                className="w-40"
              />
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    asChild={valid}
                    size="icon-sm"
                    variant="ghost"
                    disabled={!valid}
                    aria-label="Try it"
                  >
                    {valid ? (
                      <a
                        href={searchUrl(site.url.trim(), "Bleachers", "I'm Not Joking")}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        <LuExternalLink />
                      </a>
                    ) : (
                      <LuExternalLink />
                    )}
                  </Button>
                </TooltipTrigger>
                <TooltipContent>Try it: search for Bleachers - I'm Not Joking</TooltipContent>
              </Tooltip>
              <Button
                size="icon-sm"
                variant="ghost"
                aria-label={`Remove ${site.name || "this search"}`}
                onClick={() => save(sites.filter((_s, j) => j !== i))}
              >
                <LuTrash2 />
              </Button>
            </div>
          );
        })}
      </div>
      <FieldError id="search_custom_sites" />
      <Button
        className="mt-3"
        size="sm"
        variant="outline"
        onClick={() => save([...sites, { name: "", url: "", icon: "" }])}
      >
        <LuPlus /> Add a search
      </Button>
    </Section>
  );
}
