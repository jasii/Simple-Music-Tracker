import { createContext, useContext, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { LuChevronDown, LuEye, LuEyeOff } from "react-icons/lu";
import { api } from "../../api";
import type { PluginConfigField, PluginInfo } from "../../types";
import { Button } from "../../components/ui/button";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "../../components/ui/accordion";
import { Card, CardContent } from "../../components/ui/card";
import { Checkbox } from "../../components/ui/checkbox";
import { Switch } from "../../components/ui/switch";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "../../components/ui/collapsible";
import { Input } from "../../components/ui/input";
import { Label as UiLabel } from "../../components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "../../components/ui/select";
import { Textarea } from "../../components/ui/textarea";
import { Separator } from "../../components/ui/separator";
import { Badge } from "../../components/ui/badge";
import { ServiceIcon } from "../../components/ServiceIcon";
import { reason } from "../../lib/toastError";
import type { SetOptions } from "./useSettingsForm";

// What every settings pane receives from the shell: read a value, write a
// value (saved by itself), and write anything still queued right now -- used
// before a test or a scan so it sees what was just typed.
export interface SettingsProps {
  get: (k: string) => string;
  set: (k: string, v: string, options?: SetOptions) => void;
  flush: () => Promise<void>;
}

// What is wrong with a field, by setting key, for the message under it.
export const FieldErrors = createContext<Record<string, string>>({});

export function useFieldError(key: string) {
  const message = useContext(FieldErrors)[key];
  return {
    message,
    // Spread onto the field itself.
    invalid: message ? { "aria-invalid": true, "aria-describedby": `${key}-error` } : {},
  };
}

export function FieldError({ id }: { id: string }) {
  const { message } = useFieldError(id);
  if (!message) return null;
  return <p id={`${id}-error`} className="mt-1 text-sm text-destructive">{message}</p>;
}

// What a plugin card needs on top of that: the last test result per plugin
// and the button handler.
export interface PluginTestProps {
  testResult: Record<string, string>;
  onTest: (kind: string, key: string) => void;
}

// Plugin health checks. Saves the current form first so the test uses the
// values just typed.
export function usePluginTest(flush: () => Promise<void>) {
  const [results, setResults] = useState<Record<string, string>>({});
  function test(kind: string, key: string) {
    setResults((p) => ({ ...p, [key]: "Checking..." }));
    flush()
      .then(() => api.pluginTest(kind, key))
      .then((r) => setResults((p) => ({ ...p, [key]: (r.ok ? "OK - " : "Failed - ") + (r.message || "") })))
      .catch((err) => setResults((p) => ({ ...p, [key]: `Check failed. ${reason(err)}` })));
  }
  return { results, test };
}

// Short text under a control. `more` holds the longer explanation, folded
// behind a "Learn more" so the pane reads as settings, not documentation.
export function Hint({ children, more }: { children: React.ReactNode; more?: React.ReactNode }) {
  if (!more) return <p className="mt-1 mb-3 text-sm text-muted-foreground">{children}</p>;
  return (
    <div className="mt-1 mb-3">
      <p className="text-sm text-muted-foreground">{children}</p>
      <LearnMore>{more}</LearnMore>
    </div>
  );
}

export function LearnMore({ children }: { children: React.ReactNode }) {
  return (
    <Collapsible className="mt-1">
      <CollapsibleTrigger
        type="button"
        className="group inline-flex min-h-6 items-center gap-1 rounded-sm text-xs max-sm:min-h-8 text-muted-foreground hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none"
      >
        Learn more
        <LuChevronDown aria-hidden className="size-3 transition-transform group-data-[state=open]:rotate-180" />
      </CollapsibleTrigger>
      <CollapsibleContent>
        <div className="mt-1 text-sm text-muted-foreground">{children}</div>
      </CollapsibleContent>
    </Collapsible>
  );
}

export function Label({ htmlFor, children }: { htmlFor?: string; children: React.ReactNode }) {
  return <UiLabel htmlFor={htmlFor} className="mt-3 mb-1.5 font-semibold">{children}</UiLabel>;
}
// Card headings are h2 on their own, h3 under a GroupHeading (see Nested), so
// a screen reader's heading list nests the way the page does.
const HeadingDepth = createContext<2 | 3>(2);
/** Wrap the cards that follow a GroupHeading: their Legends become h3. */
export function Nested({ children }: { children: React.ReactNode }) {
  return <HeadingDepth.Provider value={3}>{children}</HeadingDepth.Provider>;
}
export function Legend({ children }: { children: React.ReactNode }) {
  const Tag = useContext(HeadingDepth) === 3 ? "h3" : "h2";
  return <Tag className="mb-2 text-lg font-semibold">{children}</Tag>;
}
// A heading over several cards: names the part of a pane they belong to.
export function GroupHeading({ children, note }: { children: React.ReactNode; note?: React.ReactNode }) {
  return (
    <div className="mt-8 mb-3">
      <h2 className="text-xl font-semibold">{children}</h2>
      {note && <p className="mt-0.5 text-sm text-muted-foreground">{note}</p>}
    </div>
  );
}

// A value that shouldn't be sitting in plain sight -- an API key, a session
// cookie, an email address. Hidden until asked for, because the usual reason
// this page is open is to change something else entirely.
// Secrets come back from the server blank, with "<key>__set" saying one is
// stored (app/secrets_policy.py). A blank save keeps it; CLEAR empties it.
export const CLEAR_SECRET = "__clear__";
export const isSaved = (get: (k: string) => string, key: string) => String(get(key + "__set")) === "true";

export function Secret({
  id,
  value: raw,
  onChange,
  placeholder,
  multiline,
  saved,
}: {
  id: string;
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
  multiline?: boolean;
  /** One is stored on the server (its value never comes back). */
  saved?: boolean;
}) {
  const [shown, setShown] = useState(false);
  const { invalid } = useFieldError(id);
  const clearing = raw === CLEAR_SECRET;
  const value = clearing ? "" : raw;
  if (clearing) placeholder = "Will be removed when saved";
  else if (saved && !value) placeholder = "Saved · type to replace";
  return (
    <div className="flex items-start gap-2">
      {shown && multiline ? (
        <Textarea
          {...invalid}
          id={id}
          rows={1}
          wrap="off"
          autoComplete="off"
          placeholder={placeholder}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className="h-9 min-h-0 flex-1 resize-none overflow-hidden field-sizing-fixed font-mono text-xs whitespace-nowrap"
        />
      ) : (
        <Input
          {...invalid}
          id={id}
          // A masked textarea isn't a thing, so a hidden multi-line secret
          // shows as one masked line; revealing it restores the textarea.
          type={shown ? "text" : "password"}
          autoComplete="new-password"
          placeholder={placeholder}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className={multiline && shown ? "font-mono text-xs" : undefined}
        />
      )}
      <Button
        type="button"
        size="icon-sm"
        variant="outline"
        aria-label={shown ? "Hide value" : "Show value"}
        aria-pressed={shown}
        onClick={() => setShown((v) => !v)}
      >
        {shown ? <LuEyeOff /> : <LuEye />}
      </Button>
      {saved && !value && !clearing && (
        <Button type="button" size="sm" variant="ghost" onClick={() => onChange(CLEAR_SECRET)}>
          Clear
        </Button>
      )}
    </div>
  );
}

export function Section({ children }: { children: React.ReactNode }) {
  return (
    <Card className="mb-4">
      <CardContent>{children}</CardContent>
    </Card>
  );
}
// A group of settings inside a card: ruled off from what came before, named,
// and given a line of its own explaining what the group is for.
export function SubHeading({ children, note, first }: {
  children: React.ReactNode;
  note?: React.ReactNode;
  first?: boolean;
}) {
  return (
    <>
      {!first && <Separator className="mt-5 mb-3" />}
      <div className="flex flex-wrap items-baseline gap-x-2">
        <h3 className="font-semibold">{children}</h3>
        {note && <span className="text-xs text-muted-foreground">{note}</span>}
      </div>
    </>
  );
}
// Something you set up once and then leave alone: named, folded, out of the
// way of the settings that get changed.
export function FoldedCard({ title, children }: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <Card className="mb-4">
      <CardContent>
        <Accordion type="single" collapsible>
          <AccordionItem value={title} className="border-b-0">
            <AccordionTrigger className="min-h-8 items-center py-0 hover:no-underline">
              <span className="text-lg font-semibold">{title}</span>
            </AccordionTrigger>
            <AccordionContent className="pb-0">
              <Separator className="mt-3 mb-1" />
              {children}
            </AccordionContent>
          </AccordionItem>
        </Accordion>
      </CardContent>
    </Card>
  );
}

// A checkbox, for picking several things out of a list. A single on/off
// setting is a Toggle instead.
export function Check({
  checked,
  onChange,
  children,
}: {
  checked: boolean;
  onChange: (c: boolean) => void;
  children: React.ReactNode;
}) {
  return (
    <label className="flex cursor-pointer items-center gap-2 font-semibold">
      <Checkbox checked={checked} onCheckedChange={(c) => onChange(c === true)} />
      <span>{children}</span>
    </label>
  );
}

// A single on/off setting.
export function Toggle({
  checked,
  onChange,
  children,
  disabled,
}: {
  checked: boolean;
  onChange: (c: boolean) => void;
  children: React.ReactNode;
  disabled?: boolean;
}) {
  return (
    <label className={"flex items-center gap-2 font-semibold " + (disabled ? "cursor-not-allowed" : "cursor-pointer")}>
      <Switch checked={checked} disabled={disabled} onCheckedChange={(c) => onChange(c === true)} />
      <span>{children}</span>
    </label>
  );
}

export function fmtBytes(n?: number): string {
  if (!n) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let i = 0;
  let v = n;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  return (i === 0 ? v : v.toFixed(1)) + " " + units[i];
}

// Relative "time since" for a unix-epoch-seconds timestamp.
export function fmtAgo(epoch?: number | null): string {
  if (!epoch) return "never";
  const s = Math.max(0, Math.floor(Date.now() / 1000 - epoch));
  if (s < 60) return "just now";
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ago`;
  return `${Math.floor(h / 24)}d ago`;
}

// "every 12 hours" / "every 30 minutes", from a count of seconds.
export function fmtEvery(seconds: number): string {
  if (seconds % 3600 === 0) {
    const h = seconds / 3600;
    return `every ${h} hour${h === 1 ? "" : "s"}`;
  }
  const m = Math.round(seconds / 60);
  return `every ${m} minute${m === 1 ? "" : "s"}`;
}

// "in 4m" / "in 2h 5m", from a unix timestamp in the future.
export function fmtIn(epoch?: number | null): string {
  if (!epoch) return "-";
  const s = Math.max(0, Math.round(epoch - Date.now() / 1000));
  if (s < 60) return "in <1m";
  const m = Math.floor(s / 60) % 60;
  const h = Math.floor(s / 3600);
  return h ? `in ${h}h ${m}m` : `in ${m}m`;
}

// Which option a stored value selects. A number that was written as "24.0"
// still means the "24" option, and an unset value takes the first one, so the
// dropdown never renders blank.
export function selectValue(stored: string, options?: { value: string; label: string }[]) {
  const opts = options ?? [];
  if (opts.some((o) => o.value === stored)) return stored;
  const asNumber = Number(stored);
  if (stored && Number.isFinite(asNumber)) {
    const hit = opts.find((o) => Number(o.value) === asNumber);
    if (hit) return hit.value;
  }
  return opts[0]?.value ?? "";
}

// Whether a plugin is on right now reflects the live form value, not the
// (possibly cached) `enabled` from the query, so toggling shows config at once.
export const pluginOn = (p: PluginInfo, get: (k: string) => string) =>
  !p.enabled_setting || get(p.enabled_setting) !== "false";

// Config inputs for one plugin card. Every kind declares its fields the same
// way (app/plugins), so discovery, libraries and downloaders share this.
export function PluginFields({
  fields,
  get,
  set,
}: {
  fields: PluginConfigField[];
  get: (k: string) => string;
  set: SettingsProps["set"];
}) {
  const errors = useContext(FieldErrors);
  // Addresses, paths, keys and passwords: not saved half typed.
  const type = (k: string, v: string) => set(k, v, { commit: "blur" });
  const invalid = (k: string) =>
    errors[k] ? { "aria-invalid": true, "aria-describedby": `${k}-error` } : {};
  return (
    <>
      {fields.map((f) =>
        f.type === "checkbox" ? (
          <div key={f.key} className="mt-3">
            <Toggle checked={get(f.key) === "true"} onChange={(c) => set(f.key, c ? "true" : "false")}>
              {f.label}
            </Toggle>
            {f.help && <Hint>{f.help}</Hint>}
          </div>
        ) : (
          <div key={f.key} className="mt-3">
            <Label htmlFor={f.key}>{f.label}</Label>
            {f.type === "select" ? (
              <Select value={selectValue(get(f.key), f.options)}
                      onValueChange={(v) => set(f.key, v)}>
                <SelectTrigger id={f.key} className="w-auto"><SelectValue /></SelectTrigger>
                <SelectContent>
                  {(f.options ?? []).map((o) => (
                    <SelectItem key={o.value} value={o.value}>{o.label}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            ) : f.type === "password" || f.secret ? (
              // Keys, cookies and webhook URLs: masked, with a reveal button.
              <Secret
                id={f.key}
                value={get(f.key)}
                onChange={(v) => type(f.key, v)}
                placeholder={f.placeholder}
                multiline={f.type === "textarea"}
                saved={isSaved(get, f.key)}
              />
            ) : f.type === "textarea" ? (
              <Textarea
                rows={1}
                id={f.key}
                wrap="off"
                autoComplete="off"
                placeholder={f.placeholder}
                value={get(f.key)}
                onChange={(e) => type(f.key, e.target.value)}
                {...invalid(f.key)}
                className="h-9 min-h-0 resize-none overflow-hidden field-sizing-fixed font-mono text-xs whitespace-nowrap"
              />
            ) : (
              <Input
                id={f.key}
                type="text"
                autoComplete="off"
                placeholder={f.placeholder}
                value={get(f.key)}
                onChange={(e) => type(f.key, e.target.value)}
                {...invalid(f.key)}
              />
            )}
            <FieldError id={f.key} />
            {f.help && <Hint>{f.help}</Hint>}
          </div>
        ),
      )}
    </>
  );
}

// Short names for the fields a metadata source can answer, for its chips.
const PROVIDES_LABELS: Record<string, string> = {
  artist_image: "photos",
  artist_bio: "biographies",
  artist_genres: "genre tags",
  album_art: "album covers",
};

// One plugin card: name, description, Test button, Enabled toggle and (when on)
// its config fields. Shared by the downloader, solver, metadata and notifier
// lists -- discovery and libraries have their own because they also show
// scrape and scan progress.
export function PluginCard({
  p,
  on,
  get,
  set,
  testResult,
  onTest,
}: {
  p: PluginInfo;
  on: boolean;
  get: (k: string) => string;
  set: SettingsProps["set"];
} & PluginTestProps) {
  return (
    <Section>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1 basis-40">
          <Legend>
            <span className="flex items-center gap-2">
              <ServiceIcon name={p.icon} size={18} />
              {p.label}
            </span>
          </Legend>
          {p.description && (
            <p className="mb-1 text-sm text-muted-foreground">{p.description}</p>
          )}
          {/* Metadata sources: which fields this one can answer. */}
          {(p.provides ?? []).length > 0 && (
            <p className="mb-1 flex flex-wrap gap-1">
              {(p.provides ?? []).map((cap) => (
                <Badge key={cap} variant="outline" className="px-1 py-0 text-xs leading-4">
                  {PROVIDES_LABELS[cap] ?? cap}
                </Badge>
              ))}
            </p>
          )}
        </div>
        <div className="ml-auto flex max-w-full flex-col items-end gap-1">
          <div className="flex items-center gap-3">
            {p.has_test && on && (
              <Button size="xs" variant="outline" onClick={() => onTest(p.kind, p.key)}>
                Test
              </Button>
            )}
            {p.enabled_setting && (
              <Toggle checked={on} onChange={(c) => set(p.enabled_setting!, c ? "true" : "false")}>
                Enabled
              </Toggle>
            )}
          </div>
          {p.has_test && testResult[p.key] && (
            <p className="text-right text-sm text-muted-foreground">{testResult[p.key]}</p>
          )}
        </div>
      </div>

      {on && <PluginFields fields={p.config_fields} get={get} set={set} />}
    </Section>
  );
}

// Every plugin of one kind (downloader, solver, metadata, notifier) as a list
// of cards, with an optional heading and a one-line hint above them.
export function PluginList({
  kind,
  heading,
  hint,
  more,
  get,
  set,
  testResult,
  onTest,
}: {
  kind: string;
  heading?: string;
  hint?: React.ReactNode;
  more?: React.ReactNode;
  get: (k: string) => string;
  set: SettingsProps["set"];
} & PluginTestProps) {
  const { data } = useQuery({
    queryKey: ["plugins", kind],
    queryFn: () => api.plugins(kind),
  });
  const plugins = data?.plugins ?? [];
  return (
    <div>
      {heading && <Legend>{heading}</Legend>}
      {hint && <Hint more={more}>{hint}</Hint>}
      {plugins.map((p) => (
        <PluginCard key={p.key} p={p} on={pluginOn(p, get)} get={get} set={set}
                    testResult={testResult} onTest={onTest} />
      ))}
    </div>
  );
}
