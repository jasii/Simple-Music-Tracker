import { useCallback, useEffect, useState, useSyncExternalStore } from "react";
import { api } from "../../api";
import type { Settings as SettingsT } from "../../types";
import { reason } from "../../lib/toastError";
import { saver } from "./saver";

export interface SetOptions {
  /** Save when the field is left or Enter is pressed, not while typing. */
  commit?: "blur";
}

// A switch or a select is a finished choice; only typing is worth waiting on.
function typingDelay(): number {
  const el = document.activeElement;
  const typing = el instanceof HTMLTextAreaElement ||
    (el instanceof HTMLInputElement && !["checkbox", "radio", "button", "range"].includes(el.type));
  return typing ? 700 : 0;
}

/**
 * The settings form both Settings and the setup wizard edit: values read
 * once from the server, and every change written by itself (saver.ts), so
 * there is no Save button to forget to press. Only the keys that actually
 * changed are sent, which also means two panes can't overwrite each other's
 * fields. Nothing can be changed until the values have arrived.
 */
export function useSettingsForm() {
  const [form, setForm] = useState<SettingsT>({});
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const [loadError, setLoadError] = useState("");
  const save = useSyncExternalStore(saver.subscribe, saver.state);

  // Once loaded there's no reload: with changes saving themselves, the form
  // already matches the server. This only runs again if the first read failed.
  const load = useCallback(() => {
    setStatus("loading");
    api.settings().then(
      (values) => {
        // A change still waiting to be written is newer than what was read.
        setForm({ ...values, ...saver.unsent() });
        setStatus("ready");
      },
      (err) => {
        setLoadError(reason(err));
        setStatus("error");
      },
    );
  }, []);

  useEffect(() => {
    saver.clearMessages();
    load();
    // The Subsonic password is write-only: the server swaps it for a token,
    // so drop it from the form once it's gone through.
    const stop = saver.onSent((values) => {
      if (values.subsonic_password) {
        setForm((f) => (f.subsonic_password === values.subsonic_password ? { ...f, subsonic_password: "" } : f));
      }
    });
    return () => {
      stop();
      saver.leave();
    };
  }, [load]);

  const get = (k: string) => form[k] ?? "";
  const set = (k: string, v: string, options?: SetOptions) => {
    if (status !== "ready") return;
    setForm((p) => ({ ...p, [k]: v }));
    // Clearing a stored secret is a button press, with no field to leave.
    if (options?.commit === "blur" && v !== "__clear__") saver.hold(k, v);
    else saver.queue({ [k]: v }, typingDelay());
  };

  return {
    get,
    set,
    queue: (values: Record<string, string>) => saver.queue(values),
    flush: () => saver.flush(),
    commit: () => saver.commit(),
    status,
    loadError,
    retry: load,
    save,
  };
}

export type SettingsForm = ReturnType<typeof useSettingsForm>;
