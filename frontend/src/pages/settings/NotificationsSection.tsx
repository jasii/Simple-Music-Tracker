import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "../../api";
import type { NavConfig } from "../../types";
import { Alert, AlertDescription } from "../../components/ui/alert";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "../../components/ui/select";
import { Textarea } from "../../components/ui/textarea";
import {
  FoldedCard,
  Hint,
  isSaved,
  Label,
  Legend,
  PluginList,
  Secret,
  Section,
  Toggle,
  usePluginTest,
  FieldError,
} from "./shared";
import type { SettingsProps } from "./shared";
import { reason } from "../../lib/toastError";

const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

// The weekly Discover digest (app/digest.py): this week's top picks by the
// For you ranking, sent to the notifiers that tick "Weekly Discover picks".
function DigestSection({ get, set, flush }: SettingsProps) {
  const { data: preview, refetch } = useQuery({
    queryKey: ["discoverDigest"],
    queryFn: () => api.discoverDigest(),
    staleTime: 60_000,
  });
  const [result, setResult] = useState("");
  const [busy, setBusy] = useState(false);
  function sendNow() {
    setBusy(true);
    setResult("");
    api
      .discoverDigestSend()
      .then((r) => setResult(r.message))
      .catch(() => setResult("Could not send it."))
      .finally(() => setBusy(false));
  }
  const on = get("discover_digest_enabled") === "true";
  return (
    <Section>
      <Legend>Weekly Discover digest</Legend>
      <Hint
        more={
          <>
            Once a week, the Discover releases from the past six days and the week ahead are
            ranked the way the page's "For you" sort ranks them, and the top ones are sent as one
            message. Records you own or have already played are left out. It goes to every
            notifier above with "Weekly Discover picks" ticked.
          </>
        }
      >
        A weekly message with the top Discover picks, sent to notifiers with "Weekly Discover picks" ticked.
      </Hint>
      <Toggle
        checked={on}
        onChange={(c) => {
          set("discover_digest_enabled", c ? "true" : "false");
          // The preview reads the saved settings. A failed save is announced by the form.
          flush().then(() => refetch(), () => {});
        }}
      >
        Send the digest every week
      </Toggle>
      <div className="mt-1 flex flex-wrap items-end gap-3">
        <div>
          <Label htmlFor="discover_digest_day">Day</Label>
          <Select value={get("discover_digest_day") || "4"} onValueChange={(v) => set("discover_digest_day", v)}>
            <SelectTrigger id="discover_digest_day" className="w-36"><SelectValue /></SelectTrigger>
            <SelectContent>
              {WEEKDAYS.map((d, i) => <SelectItem key={d} value={String(i)}>{d}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
        <div>
          <Label htmlFor="discover_digest_time">Time</Label>
          <Input
            id="discover_digest_time"
            type="time"
            className="w-32"
            value={get("discover_digest_time") || "09:00"}
            onChange={(e) => set("discover_digest_time", e.target.value)}
          />
        </div>
        <div>
          <Label htmlFor="discover_digest_count">Releases</Label>
          <Input
            id="discover_digest_count"
            type="number"
            min={1}
            max={25}
            className="w-24"
            value={get("discover_digest_count") || "10"}
            onChange={(e) => set("discover_digest_count", e.target.value)}
          />
        </div>
      </div>
      <p className="my-3 text-sm text-muted-foreground">
        {get("base_url")
          ? <>Messages link back to <span className="break-all text-foreground">{get("base_url")}</span>. </>
          : "No app address is set, so messages carry no links. "}
        <Link className="underline" to="/settings?tab=security">Change it under Security</Link>.
      </p>
      {preview && preview.subscribers === 0 && (
        <Alert className="mb-3">
          <AlertDescription>
            No notifier has "Weekly Discover picks" ticked yet, so the digest has nowhere to go.
          </AlertDescription>
        </Alert>
      )}
      {preview?.message && (
        <div className="mb-3 rounded-md border p-3">
          <p className="text-sm font-semibold">{preview.title}</p>
          <pre className="mt-1 text-xs whitespace-pre-wrap text-muted-foreground">{preview.message}</pre>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="outline" disabled={busy} onClick={sendNow}>
          {busy ? "Sending..." : "Send it now"}
        </Button>
        <span className="text-sm text-muted-foreground">
          {result ||
            (on && preview?.next_run ? `Next: ${new Date(preview.next_run * 1000).toLocaleString()}` : "")}
        </span>
      </div>
    </Section>
  );
}

// When releases are announced, where, and the generic webhook for anything
// without a service of its own.
export function NotificationsSection({ get, set, flush }: SettingsProps) {
  const { results, test } = usePluginTest(flush);
  const [webhookResult, setWebhookResult] = useState("");
  // Only for the webhook body's placeholder.
  const { data: navTpl } = useQuery({
    queryKey: ["nav"],
    queryFn: () => api.getJSON<NavConfig>("/api/nav"),
  });

  function testWebhook() {
    setWebhookResult("Sending...");
    flush()
      .then(() => api.testWebhook())
      .then((r) => setWebhookResult(r.ok ? `OK (${r.message})` : `Failed: ${r.message}`))
      .catch((err) => setWebhookResult(`Failed: ${reason(err)}`));
  }

  const beforeRelease = get("webhook_trigger") === "before_release";
  return (
    <>
      <Section>
        <Legend>When to announce a release</Legend>
        <Hint>
          Applies to every channel below: an artist set to <strong>Notify</strong>{" "}
          triggers one announcement per release, either the moment it's found or
          as its release date approaches.
        </Hint>
        <Label htmlFor="webhook_trigger">When to trigger</Label>
        <Select value={get("webhook_trigger") || "discovery"} onValueChange={(v) => set("webhook_trigger", v)}>
          <SelectTrigger id="webhook_trigger" className="w-auto"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="discovery">As soon as a release is discovered</SelectItem>
            <SelectItem value="before_release">A set time before the release date</SelectItem>
          </SelectContent>
        </Select>

        {beforeRelease && (
          <div className="mt-2">
            <Label htmlFor="webhook_lead_value">Lead time before release</Label>
            <div className="flex items-center gap-2">
              <Input id="webhook_lead_value" className="w-24" type="number" min={0} step={1} value={get("webhook_lead_value")} onChange={(e) => set("webhook_lead_value", e.target.value)} />
              <Select value={get("webhook_lead_unit") || "days"} onValueChange={(v) => set("webhook_lead_unit", v)}>
                <SelectTrigger id="webhook_lead_unit" className="w-auto"><SelectValue /></SelectTrigger>
                <SelectContent>
                  {["hours", "days", "weeks"].map((u) => <SelectItem key={u} value={u}>{u}</SelectItem>)}
                </SelectContent>
              </Select>
            </div>
            <Hint>e.g. 7 days before release. Use 0 to fire on the release date.</Hint>
          </div>
        )}
      </Section>

      <PluginList
        kind="notifier"
        heading="Notification services"
        hint="Where releases and grabs get announced."
        more="Each service picks which events it wants, so one can carry everything and another only what you act on."
        get={get}
        set={set}
        testResult={results}
        onTest={test}
      />

      <DigestSection get={get} set={set} flush={flush} />

      {/* The generic escape hatch: anything without a plugin of its own --
          Home Assistant, n8n, a script -- takes a webhook. */}
      <FoldedCard title="Custom webhook">
        <Hint>
          For anything that isn't one of the services above: your own endpoint,
          with your own headers and JSON body. Fires on the same schedule.
        </Hint>
        <Label htmlFor="webhook_url">Webhook URL</Label>
        {/* The URL is often the password too (Discord, Slack): kept on the server. */}
        <Secret
          id="webhook_url"
          placeholder="https://..."
          value={get("webhook_url")}
          onChange={(v) => set("webhook_url", v, { commit: "blur" })}
          saved={isSaved(get, "webhook_url")}
        />
        <FieldError id="webhook_url" />

        <Label htmlFor="webhook_method">Method</Label>
        <Select value={get("webhook_method") || "POST"} onValueChange={(v) => set("webhook_method", v)}>
          <SelectTrigger id="webhook_method" className="w-auto"><SelectValue /></SelectTrigger>
          <SelectContent>
            {["POST", "PUT", "GET"].map((m) => <SelectItem key={m} value={m}>{m}</SelectItem>)}
          </SelectContent>
        </Select>

        <Label htmlFor="webhook_headers">Headers (JSON object or "Key: Value" per line)</Label>
        {/* Headers usually carry a token, so they stay on the server: shown
            as "saved", replaced by typing new ones (see secrets_policy). */}
        <Secret
          id="webhook_headers"
          multiline
          value={get("webhook_headers")}
          onChange={(v) => set("webhook_headers", v, { commit: "blur" })}
          saved={isSaved(get, "webhook_headers")}
        />

        <Label htmlFor="webhook_template">Body template (JSON, supports {"{artist} {title} {release_date} {type} {image_url}"})</Label>
        <Textarea id="webhook_template" className="font-mono" rows={8} placeholder={navTpl?.default_webhook_template} value={get("webhook_template")} onChange={(e) => set("webhook_template", e.target.value)} />
        <Hint>Leave blank to use the built-in default payload.</Hint>

        <div className="flex items-center gap-2">
          <Button variant="outline" onClick={testWebhook}>Send test webhook</Button>
          <span className="text-muted-foreground">{webhookResult}</span>
        </div>
      </FoldedCard>
    </>
  );
}
