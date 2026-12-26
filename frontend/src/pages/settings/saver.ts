// Writes settings changes to the server: one save at a time, retried until it
// goes through. It lives outside React, so a change still waiting is kept (and
// still sent) after the form that made it is gone.
import { api } from "../../api";
import { ApiError } from "../../lib/apiError";

type Values = Record<string, string>;

export interface SaveState {
  phase: "idle" | "saving" | "saved" | "failed" | "refused";
  /** What the server said about values it would not take. */
  message: string;
  /** What is wrong with a field, by setting key. */
  errors: Values;
}

const RETRY_MS = [2000, 5000, 15000, 30000];

// Addresses the server or a plugin needs a scheme on, and those where
// "http://" is assumed when it's left off.
const FULL_ADDRESSES = ["base_url", "webhook_url", "subsonic_url", "plex_url", "notifier_discord_webhook"];
const SHORT_ADDRESSES = [
  "downloader_slskd_url", "notifier_gotify_server", "notifier_ntfy_server", "solver_flaresolverr_url",
];

function isAddress(value: string, needsScheme: boolean): boolean {
  if (/\s/.test(value)) return false;
  const hasScheme = value.includes("://");
  if (needsScheme && !hasScheme) return false;
  try {
    const url = new URL(hasScheme ? value : `http://${value}`);
    return /^https?:$/.test(url.protocol) && !!url.hostname;
  } catch {
    return false;
  }
}

export const isSearchUrl = (url: string) => /^https?:\/\/[^\s/]/i.test(url.trim());

/** Why a value shouldn't be sent, or "" when it can be. */
export function problemWith(key: string, value: string): string {
  if (key === "search_custom_sites") {
    let sites: { url?: string }[] = [];
    try {
      sites = JSON.parse(value || "[]");
    } catch {
      return "";
    }
    return sites.some((s) => s.url?.trim() && !isSearchUrl(s.url))
      ? "Each search URL must start with http:// or https://."
      : "";
  }
  const full = FULL_ADDRESSES.includes(key);
  if (!full && !SHORT_ADDRESSES.includes(key)) return "";
  const address = value.trim();
  if (!address || address === "__clear__" || isAddress(address, full)) return "";
  return full ? "Enter a full address, starting with http:// or https://." : "Enter an address, such as http://host:port.";
}

export function createSaver() {
  let pending: Values = {}; // to be written
  let held: Values = {}; // still being typed
  let invalid: Values = {};
  let refused: Values = {};
  let inflight: { values: Values; done: Promise<void>; keepalive: boolean } | null = null;
  let timer: ReturnType<typeof setTimeout> | null = null;
  let savedTimer: ReturnType<typeof setTimeout> | null = null;
  let failures = 0;
  let state: SaveState = { phase: "idle", message: "", errors: {} };
  const listeners = new Set<() => void>();
  const sentListeners = new Set<(values: Values) => void>();

  function emit(phase: SaveState["phase"] = state.phase) {
    state = { phase, message: Object.values(refused).join(" "), errors: { ...refused, ...invalid } };
    listeners.forEach((l) => l());
  }

  function stopTimer() {
    if (timer) clearTimeout(timer);
    timer = null;
  }

  function later(ms: number) {
    stopTimer();
    timer = setTimeout(() => {
      timer = null;
      start();
    }, ms);
  }

  // For the callers that have nobody to tell: the status already says it.
  function start(keepalive = false) {
    send(keepalive).catch(() => {});
  }

  function send(keepalive = false): Promise<void> {
    if (inflight) return inflight.done;
    stopTimer();
    const values = pending;
    pending = {};
    if (!Object.keys(values).length) return Promise.resolve();
    if (savedTimer) clearTimeout(savedTimer);
    emit("saving");
    const done = api.saveSettings(values, { keepalive }).then(
      (r) => {
        inflight = null;
        failures = 0;
        refused = { ...refused, ...r.errors };
        sentListeners.forEach((l) => l(values));
        if (Object.keys(pending).length) {
          if (!timer) start();
        } else if (Object.keys(refused).length) {
          emit("refused");
        } else {
          emit("saved");
          savedTimer = setTimeout(() => emit("idle"), 2000);
        }
        if (r.errors) throw new ApiError(Object.values(r.errors).join(" "), 400);
      },
      (err) => {
        inflight = null;
        // Newer values for the same key win.
        pending = { ...values, ...pending };
        later(RETRY_MS[Math.min(failures++, RETRY_MS.length - 1)]!);
        emit("failed");
        throw err;
      },
    );
    inflight = { values, done, keepalive };
    return done;
  }

  function forget(key: string) {
    delete invalid[key];
    delete refused[key];
  }

  /** Move what was being typed into the queue, if it is fit to send. */
  function release() {
    for (const [key, value] of Object.entries(held)) {
      const problem = problemWith(key, value);
      if (problem) {
        invalid[key] = problem;
      } else {
        pending[key] = value;
        delete held[key];
      }
    }
    emit();
  }

  return {
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => { listeners.delete(listener); };
    },
    /** Told the values each time the server has answered for them. */
    onSent(listener: (values: Values) => void) {
      sentListeners.add(listener);
      return () => { sentListeners.delete(listener); };
    },
    state: () => state,
    /** Everything the server may not have yet. */
    unsent: (): Values => ({ ...inflight?.values, ...pending, ...held }),

    queue(values: Values, delay = 0) {
      for (const key of Object.keys(values)) {
        delete held[key];
        forget(key);
      }
      pending = { ...pending, ...values };
      if (delay) {
        later(delay);
        emit("saving");
      } else {
        start();
      }
    },

    /** Keep a value until commit(): it is only half typed. */
    hold(key: string, value: string) {
      held[key] = value;
      delete pending[key];
      forget(key);
      emit();
    },

    commit() {
      if (!Object.keys(held).length) return;
      release();
      start();
    },

    /** Write everything now; rejects if any of it could not be saved. */
    async flush(): Promise<void> {
      release();
      while (inflight || Object.keys(pending).length) {
        // A save already on its way reports its own failure; whatever it
        // could not write is pending again and gets one more go here.
        if (inflight) await inflight.done.catch(() => {});
        else await send();
      }
      const problems = Object.values({ ...refused, ...invalid });
      if (problems.length) throw new ApiError(problems.join(" "), 400);
    },

    /** The form is closing: write what can be written, drop the rest. */
    leave() {
      release();
      held = {};
      invalid = {};
      refused = {};
      emit();
      start();
    },

    clearMessages() {
      invalid = {};
      refused = {};
      emit();
    },

    /** The page is going away, or may be: send with requests that outlive it. */
    hide() {
      release();
      if (!inflight) return start(true);
      if (inflight.keepalive && !Object.keys(pending).length) return;
      inflight.keepalive = true;
      api.saveSettings({ ...inflight.values, ...pending }, { keepalive: true }).catch(() => {});
    },

    online() {
      if (failures) start();
    },
  };
}

export const saver = createSaver();

if (typeof window !== "undefined") {
  window.addEventListener("pagehide", () => saver.hide());
  window.addEventListener("online", () => saver.online());
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") saver.hide();
  });
}
