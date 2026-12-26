import { act, fireEvent, screen } from "@testing-library/react";
import { toast } from "sonner";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { api } from "../api";
import { setShortcutsOn } from "../lib/playPrefs";
import { renderWithProviders } from "../test/render";
import { PreviewPlayerProvider, usePreviewPlayer, type PreviewTrack } from "./PreviewPlayer";

const tracks = (n: number): PreviewTrack[] =>
  Array.from({ length: n }, (_, i) => ({ title: `Song ${i + 1}`, src: `/s/${i + 1}.mp3` }));

function Start({ queue }: { queue: PreviewTrack[] }) {
  const { toggle, current } = usePreviewPlayer();
  return (
    <>
      <button onClick={() => toggle(queue, 0)}>start</button>
      <input aria-label="box" />
      <p data-testid="now">{current?.title}</p>
    </>
  );
}

function start(queue: PreviewTrack[]) {
  renderWithProviders(<PreviewPlayerProvider><Start queue={queue} /></PreviewPlayerProvider>);
  fireEvent.click(screen.getByText("start"));
}
const audio = () => document.querySelector("audio")!;
const now = () => screen.getByTestId("now").textContent;
const tick = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
const fail = async () => {
  fireEvent.error(audio());
  await tick(0);
};

beforeEach(() => {
  vi.useFakeTimers();
  // Node's own localStorage global hides jsdom's, and is unusable without a file.
  const store = new Map<string, string>();
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
  });
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new TypeError("offline"))));
  vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(() => Promise.resolve());
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => {});
  vi.spyOn(api, "prewarmStatus").mockResolvedValue({ running: false } as never);
  vi.spyOn(toast, "error");
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

test("skips a track that errors and says so once", async () => {
  start(tracks(3));
  // Two reports of one failure, before anything re-renders.
  const el = audio();
  act(() => {
    el.dispatchEvent(new Event("error"));
    el.dispatchEvent(new Event("error"));
  });
  await tick(0);
  expect(now()).toBe("Song 2");
  expect(toast.error).toHaveBeenCalledWith("Couldn't play Song 1, skipping");
});

test("skips a track that has not started after 12 seconds", async () => {
  vi.spyOn(HTMLMediaElement.prototype, "paused", "get").mockReturnValue(false);
  start(tracks(2));
  await tick(11_000);
  expect(now()).toBe("Song 1");
  await tick(1_000);
  expect(now()).toBe("Song 2");
});

test("leaves a track alone when autoplay is blocked", async () => {
  vi.mocked(HTMLMediaElement.prototype.play).mockImplementation(() =>
    Promise.reject(new DOMException("blocked", "NotAllowedError")));
  start(tracks(2));
  await tick(20_000);
  expect(now()).toBe("Song 1");
  expect(toast.error).not.toHaveBeenCalled();
});

test("does not skip while offline", async () => {
  vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
  start(tracks(2));
  await fail();
  await tick(20_000);
  expect(now()).toBe("Song 1");
});

test("skips a track whose lookup fails", async () => {
  vi.spyOn(api, "trackSource").mockRejectedValue(new Error("no"));
  start([{ title: "Lost", src: null }, ...tracks(1)]);
  await tick(0);
  expect(now()).toBe("Song 1");
});

test("stops after 5 failures in a row", async () => {
  start(tracks(8));
  for (let i = 0; i < 5; i += 1) await fail();
  expect(now()).toBe("Song 5");
  expect(toast.error).toHaveBeenLastCalledWith("Nothing could be played. Check your connection.");
});

test("names the player and announces the track", async () => {
  start(tracks(1));
  expect(screen.getByRole("region", { name: "Music player" })).toBeTruthy();
  await tick(1_000);
  expect(screen.getByText("Now playing Song 1")).toBeTruthy();
});

test("shortcuts: n moves on, but not while typing, with Ctrl, or switched off", () => {
  start(tracks(3));
  fireEvent.keyDown(screen.getByLabelText("box"), { key: "n" });
  fireEvent.keyDown(document.body, { key: "n", ctrlKey: true });
  setShortcutsOn(false);
  fireEvent.keyDown(document.body, { key: "n" });
  expect(now()).toBe("Song 1");
  setShortcutsOn(true);
  fireEvent.keyDown(document.body, { key: "n" });
  expect(now()).toBe("Song 2");
});
