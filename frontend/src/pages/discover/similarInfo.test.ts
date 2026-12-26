import { afterEach, expect, test, vi } from "vitest";
import { queuedSimilarInfo } from "./SimilarArtists";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("asks three at a time and gives up on a hung lookup after 10 seconds", async () => {
  vi.useFakeTimers();
  const fetch = vi.fn((_url: string, init: RequestInit) =>
    new Promise<Response>((_, reject) => init.signal!.addEventListener("abort", () => reject(new Error("aborted")))));
  vi.stubGlobal("fetch", fetch);
  const all = ["a", "b", "c", "d"].map((n) => queuedSimilarInfo(n).catch(() => "gave up"));
  await vi.advanceTimersByTimeAsync(0);
  expect(fetch).toHaveBeenCalledTimes(3);
  await vi.advanceTimersByTimeAsync(10_000);
  expect(fetch).toHaveBeenCalledTimes(4);
  await vi.advanceTimersByTimeAsync(10_000);
  expect(await Promise.all(all)).toEqual(["gave up", "gave up", "gave up", "gave up"]);
});
