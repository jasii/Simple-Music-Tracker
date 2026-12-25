import { useEffect, useRef, useState } from "react";
import { api } from "../../api";
import type { Settings as SettingsT } from "../../types";

/**
 * The settings form both Settings and the setup wizard edit: values read
 * once from the server, and every change queued and written a moment later,
 * so there is no Save button to forget to press. Only the keys that actually
 * changed are sent, which also means two panes can't overwrite each other's
 * fields.
 */
export function useSettingsForm() {
  const [form, setForm] = useState<SettingsT>({});
  const [saveResult, setSaveResult] = useState("");
  // There's no reload button: with changes saving themselves, the form
  // already matches the server, so re-reading it would look like nothing
  // happened.
  useEffect(() => {
    api.settings().then(setForm);
  }, []);

  const pending = useRef<Record<string, string>>({});
  const saveTimer = useRef<ReturnType<typeof setTimeout>>();
  const savedTimer = useRef<ReturnType<typeof setTimeout>>();

  function flush(): Promise<void> {
    if (saveTimer.current) clearTimeout(saveTimer.current);
    const values = pending.current;
    pending.current = {};
    if (!Object.keys(values).length) return Promise.resolve();
    setSaveResult("Saving...");
    return api
      .saveSettings(values)
      .then((r) => {
        // The Subsonic password is write-only: the server swaps it for a
        // token, so drop it from the form once it's gone through.
        if (values.subsonic_password) setForm((f) => ({ ...f, subsonic_password: "" }));
        if (savedTimer.current) clearTimeout(savedTimer.current);
        // A refused value stays on show until the next change.
        if (r.errors) return setSaveResult(Object.values(r.errors).join(" "));
        setSaveResult("Saved");
        savedTimer.current = setTimeout(() => setSaveResult(""), 2000);
      })
      .catch(() => {
        // Put the values back so the next change retries them together.
        pending.current = { ...values, ...pending.current };
        setSaveResult("Save failed - will retry");
      });
  }

  function queue(values: Record<string, string>) {
    pending.current = { ...pending.current, ...values };
    setSaveResult("Saving...");
    if (saveTimer.current) clearTimeout(saveTimer.current);
    // Long enough that typing a password or a URL is one write, short enough
    // that a toggle feels immediate.
    saveTimer.current = setTimeout(() => { void flush(); }, 700);
  }

  // Anything still unwritten goes out when the page is left.
  useEffect(() => () => { void flush(); }, []);

  const get = (k: string) => form[k] ?? "";
  const set = (k: string, v: string) => {
    setForm((p) => ({ ...p, [k]: v }));
    queue({ [k]: v });
  };

  return { get, set, flush, queue, saveResult };
}
