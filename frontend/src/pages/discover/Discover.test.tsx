import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { TooltipProvider } from "../../components/ui/tooltip";
import { renderWithProviders } from "../../test/render";
import Discover from "./index";

vi.mock("../../lib/listPlay", () => ({
  useRowPlayer: () => ({ activeKey: null, starting: null, playing: false, play: vi.fn() }),
}));

const release = (album: string, day: string, mbid: string | null = null) => ({
  artist: `${album} Band`, album, mbid, image: null, context: null, release_date: day, normalized_date: day,
  source: "lastfm", source_label: "Last.fm", sources: [{ key: "lastfm", label: "Last.fm" }],
});
const source = { key: "lastfm", label: "Last.fm", configured: true, count: 2, error: null, fetched_at: 1 };

let feed: { items: ReturnType<typeof release>[]; sources: object[]; refreshing: boolean };
let fail = false;
let feedCalls = 0;
beforeEach(() => {
  fail = false;
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  feedCalls = 0;
  feed = { items: [release("Alpha", "2999-01-02"), release("Beta", "2999-01-03")], sources: [source], refreshing: false };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    let body: object = {};
    if (String(url).startsWith("/api/discover/releases")) {
      feedCalls++;
      if (fail) return new Response("{}", { status: 500 });
      body = feed;
    } else if (String(url).startsWith("/api/wishlist")) body = { items: [] };
    return new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
  }));
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const show = () => renderWithProviders(<TooltipProvider><Discover /></TooltipProvider>);
const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

test("stops asking once the page is left", async () => {
  vi.useFakeTimers();
  feed.refreshing = true;
  const { unmount } = show();
  await wait(100);
  await wait(3000);
  expect(feedCalls).toBe(2);
  unmount();
  await wait(60_000);
  expect(feedCalls).toBe(2);
});

test("goes on polling after a failed request", async () => {
  vi.useFakeTimers();
  feed.refreshing = true;
  show();
  await wait(100);
  fail = true;
  await wait(3000);
  expect(screen.queryByText("Couldn't refresh.")).not.toBeNull();
  fail = false;
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  feed = { ...feed, items: [release("Gamma", "2999-01-04")], refreshing: false };
  await wait(15_000);
  expect(screen.queryByText("Gamma")).not.toBeNull();
  expect(screen.queryByText("Couldn't refresh.")).toBeNull();
});

test("a failed first load offers to try again", async () => {
  fail = true;
  show();
  const again = await screen.findByRole("button", { name: "Try again" });
  fail = false;
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  await userEvent.click(again);
  expect(await screen.findByText("Alpha")).toBeTruthy();
});

test("says the filters hide everything, and clears them", async () => {
  localStorage.setItem("discoverHidden", JSON.stringify(["lastfm"]));
  show();
  expect(await screen.findByText("These filters hide all 2 releases.")).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  expect(screen.getByText("Alpha")).toBeTruthy();
});

test("keeps a month-only release until the month is over", async () => {
  const month = new Date().toISOString().slice(0, 7);
  feed.items = [{ ...release("Sometime", month), date_precision: "month" } as ReturnType<typeof release>];
  show();
  expect(await screen.findByText("Sometime")).toBeTruthy();
});

test("lists the failed sources and why", async () => {
  feed.sources = [source, { ...source, key: "aoty", label: "AOTY", error: "blocked" }];
  show();
  await userEvent.click(await screen.findByRole("button", { name: "1 of 2 sources failed" }));
  expect(screen.getByText("blocked")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Try AOTY again" })).toBeTruthy();
});

test("an open row menu stays with its release when the list changes", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  feed.refreshing = true;
  show();
  await screen.findByText("Beta");
  const user = userEvent.setup({ advanceTimers: (ms) => vi.advanceTimersByTime(ms) });
  await user.click(screen.getByRole("button", { name: "More actions for Beta" }));
  expect(screen.getByRole("menu")).toBeTruthy();
  feed = { ...feed, items: [release("Newer", "2999-01-01"), ...feed.items], refreshing: false };
  await wait(3000);
  await waitFor(() => expect(screen.queryByText("Newer")).not.toBeNull());
  await user.click(within(screen.getByRole("menu")).getByRole("menuitem", { name: "Ignore this release" }));
  expect(screen.getByRole("alertdialog").textContent).toContain('"Beta"');
});

test("a failed follow is rolled back", async () => {
  show();
  await screen.findByText("Alpha");
  vi.mocked(fetch).mockImplementation(async () => new Response("{}", { status: 500 }));
  await userEvent.click(screen.getByRole("button", { name: "Follow Alpha Band" }));
  await waitFor(() => expect(screen.queryByRole("button", { name: "Follow Alpha Band" })).not.toBeNull());
});

test("a refused follow no longer exempts the artist from Hide followed", async () => {
  localStorage.setItem("discoverHideFollowed", "true");
  const answer = fetch;
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) =>
    String(url).startsWith("/api/artists/track-by-name")
      ? new Response("{}", { status: 500 })
      : answer(url, init),
  );
  const { client } = show();
  await userEvent.click(await screen.findByRole("button", { name: "Follow Alpha Band" }));
  await screen.findByRole("button", { name: "Follow Alpha Band" });
  // Followed some other way since: the filter must hide it on the next load.
  feed = { ...feed, items: [{ ...feed.items[0], following: true } as never, feed.items[1]] };
  await act(() => client.invalidateQueries({ queryKey: ["discover"] }));
  await waitFor(() => expect(screen.queryByText("Alpha")).toBeNull());
  expect(screen.getByText("Beta")).toBeTruthy();
});
