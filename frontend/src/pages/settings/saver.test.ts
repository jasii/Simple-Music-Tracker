import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { createSaver, problemWith } from "./saver";

let sent: { values: Record<string, string>; keepalive: boolean }[];
let down: boolean;

beforeEach(() => {
  sent = [];
  down = false;
  vi.useFakeTimers();
  vi.stubGlobal("fetch", vi.fn(async (_url: string, init: RequestInit) => {
    if (down) throw new TypeError("offline");
    sent.push({ values: JSON.parse(init.body as string), keepalive: !!init.keepalive });
    return new Response(JSON.stringify({ updated: {} }));
  }));
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const calls = () => vi.mocked(fetch).mock.calls.length;

test("retries after 2, 5, 15 and then every 30 seconds, keeping newer values", async () => {
  const saver = createSaver();
  down = true;
  saver.queue({ a: "1" });
  await vi.advanceTimersByTimeAsync(0);
  expect(saver.state().phase).toBe("failed");
  let made = 1;
  for (const wait of [2000, 5000, 15000, 30000, 30000]) {
    await vi.advanceTimersByTimeAsync(wait - 1);
    expect(calls()).toBe(made);
    await vi.advanceTimersByTimeAsync(1);
    expect(calls()).toBe(++made);
  }
  down = false;
  saver.queue({ a: "2" }, 700);
  await vi.advanceTimersByTimeAsync(700);
  expect(sent).toEqual([{ values: { a: "2" }, keepalive: false }]);
  expect(saver.state().phase).toBe("saved");
});

test("tries at once when the connection is back", async () => {
  const saver = createSaver();
  down = true;
  saver.queue({ a: "1" });
  await vi.advanceTimersByTimeAsync(0);
  down = false;
  saver.online();
  await vi.advanceTimersByTimeAsync(0);
  expect(sent).toHaveLength(1);
});

test("flush rejects when the save fails", async () => {
  const saver = createSaver();
  down = true;
  saver.queue({ a: "1" }, 700);
  await expect(saver.flush()).rejects.toThrow("Can't reach the server.");
  down = false;
  await saver.flush();
  expect(sent).toHaveLength(1);
});

test("saves one at a time", async () => {
  const saver = createSaver();
  saver.queue({ a: "1" });
  saver.queue({ b: "2" });
  expect(calls()).toBe(1);
  await vi.advanceTimersByTimeAsync(0);
  expect(sent.map((s) => s.values)).toEqual([{ a: "1" }, { b: "2" }]);
});

test("sends what is waiting with a request that outlives the page", async () => {
  const saver = createSaver();
  saver.queue({ a: "1" }, 700);
  saver.hold("subsonic_username", "sam");
  saver.hide();
  saver.hide();
  expect(sent).toEqual([{ values: { a: "1", subsonic_username: "sam" }, keepalive: true }]);
});

test("does not send a half-typed address, and flush says so", async () => {
  const saver = createSaver();
  saver.hold("base_url", "http:/");
  saver.commit();
  saver.hide();
  await expect(saver.flush()).rejects.toThrow("full address");
  expect(calls()).toBe(0);
  expect(saver.state().errors.base_url).toBeTruthy();
  saver.hold("base_url", "http://music.lan");
  expect(saver.state().errors).toEqual({});
  saver.commit();
  expect(sent).toHaveLength(1);
});

test("knows which addresses may leave the scheme off", () => {
  expect(problemWith("plex_url", "plex:32400")).not.toBe("");
  expect(problemWith("downloader_slskd_url", "localhost:5030")).toBe("");
  expect(problemWith("webhook_url", "__clear__")).toBe("");
  expect(problemWith("search_custom_sites", '[{"url":"htt"}]')).not.toBe("");
});
