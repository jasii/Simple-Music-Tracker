import { useSearchParams } from "react-router";
import {
  LuBell,
  LuCompass,
  LuDownload,
  LuLibrary,
  LuRadar,
  LuSettings,
  LuShieldCheck,
  LuWrench,
} from "react-icons/lu";
import { Button } from "../components/ui/button";
import { Card, CardContent } from "../components/ui/card";
import { GeneralSection } from "./settings/GeneralSection";
import { MonitoringSection, SourcesSection } from "./settings/LibrarySection";
import { DiscoverySection } from "./settings/DiscoverySection";
import { DownloadsSection } from "./settings/DownloadsSection";
import { NotificationsSection } from "./settings/NotificationsSection";
import { SystemSection } from "./settings/SystemSection";
import { SecuritySection } from "./settings/SecuritySection";
import { useSettingsForm } from "./settings/useSettingsForm";
import { SaveStatus, SettingsGate } from "./settings/SettingsGate";

// The settings panes, in sidebar order: the ones changed most come first, the
// ones set once and left alone last. Each is one screenful of related settings
// rather than the single long column this page used to be.
const SECTIONS = [
  // "library" kept as the key so older ?tab=library links still open it.
  { key: "library", label: "Monitoring", icon: LuRadar },
  { key: "sources", label: "Sources", icon: LuLibrary },
  { key: "discovery", label: "Discovery", icon: LuCompass },
  { key: "downloads", label: "Downloads", icon: LuDownload },
  { key: "notifications", label: "Notifications", icon: LuBell },
  { key: "general", label: "General", icon: LuSettings },
  { key: "security", label: "Security", icon: LuShieldCheck },
  { key: "system", label: "System", icon: LuWrench },
];
const SECTION_KEYS = SECTIONS.map((s) => s.key);
const DEFAULT_SECTION = SECTION_KEYS[0]!;

// Older links (?tab=metadata, ?tab=plugins ...) still land somewhere sensible:
// the panes they named were folded into the ones above.
const SECTION_ALIASES: Record<string, string> = {
  metadata: "sources",
  apis: "sources",
  plugins: "discovery",
  maintenance: "system",
  help: "system",
};

function resolveSection(tab: string | null): string {
  if (!tab) return DEFAULT_SECTION;
  if (SECTION_KEYS.includes(tab)) return tab;
  return SECTION_ALIASES[tab] ?? DEFAULT_SECTION;
}

export default function Settings() {
  const form = useSettingsForm();
  const { get, set, flush: flushNow, queue: queueSave } = form;
  // The open pane is reflected in the URL (?tab=discovery) so other pages can
  // deep-link straight to it.
  const [searchParams, setSearchParams] = useSearchParams();
  const section = resolveSection(searchParams.get("tab"));

  function changeSection(next: string) {
    // A pane that holds its own state reloads it from the server when it's
    // opened again, so write whatever is queued before leaving it.
    // A failure shows in the status line and is retried.
    flushNow().catch(() => {});
    setSearchParams(next === DEFAULT_SECTION ? {} : { tab: next }, { replace: true });
  }

  const props = { get, set, flush: flushNow };

  return (
    <div>
      {/* Header: what page this is, and whether the last change made it to
          the server. */}
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h1 className="flex items-center gap-2 text-2xl font-bold">
          <LuSettings className="size-6 text-muted-foreground" />
          Settings
        </h1>
        {/* Changes save themselves; this is the only thing that reports it.
            A line of its own on a phone, so a longer message moves nothing. */}
        <SaveStatus form={form} idle="Changes save automatically" className="basis-full sm:basis-auto" />
      </div>

      {/* Sidebar + pane, the shape a settings page this long wants: the
          sections stay visible instead of scrolling past as one column. */}
      <div className="flex flex-col gap-4 md:flex-row md:items-start">
        <Card className="py-0 md:w-56 md:shrink-0 md:py-6">
          <CardContent className="p-2">
            <nav aria-label="Settings sections" className="flex flex-row flex-wrap gap-1 md:flex-col">
              {SECTIONS.map((s) => (
                <Button
                  key={s.key}
                  variant={section === s.key ? "secondary" : "ghost"}
                  size="sm"
                  className="justify-start gap-2 md:w-full"
                  aria-current={section === s.key ? "page" : undefined}
                  onClick={() => changeSection(s.key)}
                >
                  <s.icon className="size-4 text-muted-foreground" />
                  {s.label}
                </Button>
              ))}
            </nav>
          </CardContent>
        </Card>

        <div className="min-w-0 flex-1">
          <SettingsGate form={form}>
            {section === "library" && <MonitoringSection {...props} />}
            {section === "sources" && <SourcesSection {...props} />}
            {section === "discovery" && <DiscoverySection {...props} />}
            {section === "downloads" && <DownloadsSection {...props} />}
            {section === "notifications" && <NotificationsSection {...props} />}
            {section === "general" && <GeneralSection {...props} queue={queueSave} />}
            {section === "security" && <SecuritySection {...props} />}
            {section === "system" && <SystemSection get={get} set={set} />}
          </SettingsGate>
        </div>
      </div>
    </div>
  );
}
