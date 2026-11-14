import { useEffect, useRef, useState } from "react";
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
import { api } from "../api";
import type { Settings as SettingsT } from "../types";
import { Button } from "../components/ui/button";
import { Card, CardContent } from "../components/ui/card";
import { GeneralSection } from "./settings/GeneralSection";
import { MonitoringSection, SourcesSection } from "./settings/LibrarySection";
import { DiscoverySection } from "./settings/DiscoverySection";
import { DownloadsSection } from "./settings/DownloadsSection";
import { NotificationsSection } from "./settings/NotificationsSection";
import { SystemSection } from "./settings/SystemSection";
import { SecuritySection } from "./settings/SecuritySection";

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
  const [form, setForm] = useState<SettingsT>({});
  const [saveResult, setSaveResult] = useState("");
  // The open pane is reflected in the URL (?tab=discovery) so other pages can
  // deep-link straight to it.
  const [searchParams, setSearchParams] = useSearchParams();
  const [section, setSection] = useState(() => resolveSection(searchParams.get("tab")));

  // Initial load of everything this page shows. There's no reload button: with
  // changes saving themselves, the form already matches the server, so re-
  // reading it would look like nothing happened.
  useEffect(() => {
    api.settings().then(setForm);
  }, []);

  const get = (k: string) => form[k] ?? "";
  const set = (k: string, v: string) => {
    setForm((p) => ({ ...p, [k]: v }));
    queueSave({ [k]: v });
  };

  // Settings save themselves: every change is queued and written a moment
  // later, so there is no Save button to forget to press. Only the keys that
  // actually changed are sent, which also means two panes can't overwrite
  // each other's fields.
  const pending = useRef<Record<string, string>>({});
  const saveTimer = useRef<ReturnType<typeof setTimeout>>();
  const savedTimer = useRef<ReturnType<typeof setTimeout>>();

  function flushNow(): Promise<void> {
    if (saveTimer.current) clearTimeout(saveTimer.current);
    const values = pending.current;
    pending.current = {};
    if (!Object.keys(values).length) return Promise.resolve();
    setSaveResult("Saving...");
    return api
      .saveSettings(values)
      .then(() => {
        // The Subsonic password is write-only: the server swaps it for a
        // token, so drop it from the form once it's gone through.
        if (values.subsonic_password) setForm((f) => ({ ...f, subsonic_password: "" }));
        setSaveResult("Saved");
        if (savedTimer.current) clearTimeout(savedTimer.current);
        savedTimer.current = setTimeout(() => setSaveResult(""), 2000);
      })
      .catch(() => {
        // Put the values back so the next change retries them together.
        pending.current = { ...values, ...pending.current };
        setSaveResult("Save failed - will retry");
      });
  }

  function queueSave(values: Record<string, string>) {
    pending.current = { ...pending.current, ...values };
    setSaveResult("Saving...");
    if (saveTimer.current) clearTimeout(saveTimer.current);
    // Long enough that typing a password or a URL is one write, short enough
    // that a toggle feels immediate.
    saveTimer.current = setTimeout(() => { void flushNow(); }, 700);
  }

  // Anything still unwritten goes out when the page is left.
  useEffect(() => () => { void flushNow(); }, []);

  function changeSection(next: string) {
    // A pane that holds its own state reloads it from the server when it's
    // opened again, so write whatever is queued before leaving it.
    void flushNow();
    setSection(next);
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
        <div className="flex flex-wrap items-center gap-2">
          {/* Changes save themselves; this is the only thing that reports it. */}
          <span className="text-sm text-muted-foreground">
            {saveResult || "Changes save automatically"}
          </span>
        </div>
      </div>

      {/* Sidebar + pane, the shape a settings page this long wants: the
          sections stay visible instead of scrolling past as one column. */}
      <div className="flex flex-col gap-4 md:flex-row md:items-start">
        <Card className="md:w-56 md:shrink-0">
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
          {section === "library" && <MonitoringSection {...props} />}
          {section === "sources" && <SourcesSection {...props} />}
          {section === "discovery" && <DiscoverySection {...props} />}
          {section === "downloads" && <DownloadsSection {...props} />}
          {section === "notifications" && <NotificationsSection {...props} />}
          {section === "general" && <GeneralSection {...props} queue={queueSave} />}
          {section === "security" && <SecuritySection {...props} />}
          {section === "system" && <SystemSection get={get} set={set} />}
        </div>
      </div>
    </div>
  );
}
