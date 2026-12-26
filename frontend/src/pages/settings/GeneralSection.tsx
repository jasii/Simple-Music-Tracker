import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../../api";
import type { NavConfig } from "../../types";
import { Button } from "../../components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "../../components/ui/select";
import { Switch } from "../../components/ui/switch";
import { setShortcutsOn, shortcutsOn } from "../../lib/playPrefs";
import { statusBadge, statusText } from "../../lib/status";
import { Hint, Label, Legend, Section, SubHeading, Toggle } from "./shared";
import type { SettingsProps } from "./shared";

interface NavRow {
  key: string;
  label: string;
  show: boolean;
}

export function GeneralSection({
  get,
  set,
  queue,
}: SettingsProps & { queue: (values: Record<string, string>) => void }) {
  const [navRows, setNavRows] = useState<NavRow[]>([]);
  const dragKey = useRef<string | null>(null);
  const [shortcuts, setShortcuts] = useState(shortcutsOn);

  useEffect(() => {
    api.getJSON<NavConfig>("/api/nav").then((n) => {
      setNavRows(n.items.map((it) => ({ key: it.key, label: it.label, show: !it.hidden })));
    });
  }, []);

  // Nav order: first row is home and locked-on; settings is locked-on too.
  const navOrder = useMemo(() => navRows.map((r) => r.key).join(","), [navRows]);
  const navHidden = useMemo(
    () => navRows.filter((r, i) => i !== 0 && r.key !== "settings" && !r.show).map((r) => r.key).join(","),
    [navRows],
  );

  // Nav order and hidden pages live in the same settings table, but they're
  // edited by dragging rather than typing, so they queue on change.
  const navLoaded = useRef(false);
  useEffect(() => {
    if (!navRows.length) return;
    if (!navLoaded.current) { navLoaded.current = true; return; }
    queue({ nav_order: navOrder, nav_hidden: navHidden });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [navOrder, navHidden]);

  function onDragOver(e: React.DragEvent, overKey: string) {
    e.preventDefault();
    const from = dragKey.current;
    if (!from || from === overKey) return;
    setNavRows((prev) => {
      const rows = [...prev];
      const fromIdx = rows.findIndex((r) => r.key === from);
      const toIdx = rows.findIndex((r) => r.key === overKey);
      if (fromIdx < 0 || toIdx < 0) return prev;
      const [moved] = rows.splice(fromIdx, 1);
      rows.splice(toIdx, 0, moved);
      return rows;
    });
  }
  function moveRow(index: number, delta: number) {
    setNavRows((prev) => {
      const to = index + delta;
      if (to < 0 || to >= prev.length) return prev;
      const rows = [...prev];
      const [moved] = rows.splice(index, 1);
      rows.splice(to, 0, moved);
      return rows;
    });
  }
  function toggleShow(key: string, checked: boolean) {
    setNavRows((prev) => prev.map((r) => (r.key === key ? { ...r, show: checked } : r)));
  }

  return (
    <>
      <Section>
        <Legend>Appearance</Legend>
        <Label htmlFor="default_theme">Default theme</Label>
        <Select value={get("default_theme") || "dark"} onValueChange={(v) => set("default_theme", v)}>
          <SelectTrigger id="default_theme" className="w-auto"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="dark">Dark (AMOLED)</SelectItem>
            <SelectItem value="light">Light</SelectItem>
          </SelectContent>
        </Select>
        <Hint>The toggle in the header overrides this per device.</Hint>
        <SubHeading note="How much explaining the pages do.">Page text</SubHeading>
        <div className="mt-3">
          <Toggle checked={get("hide_page_descriptions") === "true"} onChange={(c) => set("hide_page_descriptions", c ? "true" : "false")}>
            Hide page descriptions
          </Toggle>
          <Hint>Hides the short intro text under the title on the Discover, Upcoming and Following pages.</Hint>
        </div>
      </Section>

      <Section>
        <Legend>Player</Legend>
        <Toggle checked={shortcuts} onChange={(on) => { setShortcutsOn(on); setShortcuts(on); }}>
          Keyboard shortcuts
        </Toggle>
        <Hint>
          Space plays or pauses, N next track, P previous track, Shift+N next artist. Works while something
          is in the player. Remembered on this device.
        </Hint>
      </Section>

      <Section>
        <Legend>Navigation &amp; home page</Legend>
        <Hint>Drag the tabs, or use the up and down buttons, to reorder. The tab at the top is your home page.</Hint>
        <div className="flex flex-col gap-2">
          {navRows.map((row, i) => {
            const isHome = i === 0;
            const locked = isHome || row.key === "settings";
            return (
              <div
                key={row.key}
                className={"flex cursor-grab items-center gap-3 rounded-md border px-2 py-2 " + (isHome ? statusBadge("ok") : "")}
                draggable
                onDragStart={() => { dragKey.current = row.key; }}
                onDragEnd={() => { dragKey.current = null; }}
                onDragOver={(e) => onDragOver(e, row.key)}
              >
                <span aria-hidden="true" className="select-none text-muted-foreground">⋮⋮</span>
                <span className="flex-1 font-semibold">{row.label}</span>
                {isHome && <span className={"text-xs uppercase " + statusText("ok")}>home</span>}
                <div className="flex gap-1">
                  <Button type="button" variant="outline" size="icon-xs" aria-label={`Move ${row.label} up`} disabled={i === 0} onClick={() => moveRow(i, -1)}>↑</Button>
                  <Button type="button" variant="outline" size="icon-xs" aria-label={`Move ${row.label} down`} disabled={i === navRows.length - 1} onClick={() => moveRow(i, 1)}>↓</Button>
                </div>
                {row.key !== "settings" && (
                  <label className="flex cursor-pointer items-center gap-2 text-sm">
                    <Switch
                      size="sm"
                      checked={isHome ? true : row.show}
                      disabled={locked}
                      onCheckedChange={(c) => toggleShow(row.key, c === true)}
                    />
                    <span>Show</span>
                  </label>
                )}
              </div>
            );
          })}
        </div>
      </Section>
    </>
  );
}
