import { screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { TooltipProvider } from "../components/ui/tooltip";
import { renderWithProviders } from "../test/render";
import Upcoming from "./Upcoming";

const player = vi.hoisted(() => ({ activeKey: null as string | null }));
vi.mock("../lib/listPlay", () => ({
  useRowPlayer: () => ({ activeKey: player.activeKey, starting: null, playing: false, play: vi.fn() }),
}));
vi.mock("../components/PreviewPlayer", () => ({ usePreviewPlayer: () => ({ toggle: vi.fn() }) }));

// Forty releases, a day apart.
const releases = Array.from({ length: 40 }, (_, i) => {
  const d = new Date(Date.UTC(2027, 0, 1 + i)).toISOString().slice(0, 10);
  return {
    id: i + 1, artist_id: i + 1, artist_name: `Artist ${i + 1}`, title: `Record ${i + 1}`, mbid: null,
    release_date: d, normalized_date: d, date_precision: "day", days_until: i, primary_type: "Album",
    image_url: null, subscription: "subscribed",
  };
});

let fail = false;
beforeEach(() => {
  fail = false;
  player.activeKey = null;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (String(url).startsWith("/api/upcoming/releases") && fail) return new Response("{}", { status: 500 });
    const body = String(url).startsWith("/api/upcoming/releases") ? { releases } : {};
    return new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
  }));
});
afterEach(() => vi.unstubAllGlobals());

const rows = () => document.querySelectorAll('[data-row="release"]').length;

test("draws the first 30 rows only", async () => {
  renderWithProviders(<TooltipProvider><Upcoming /></TooltipProvider>);
  await screen.findAllByText("Record 1");
  expect(rows()).toBe(30);
  expect(screen.queryByText("Record 35")).toBeNull();
});

test("draws as far as a later release that is jumped to", async () => {
  player.activeKey = "upcoming:artist 35|record 35";
  renderWithProviders(<TooltipProvider><Upcoming /></TooltipProvider>);
  expect(await screen.findByText("Record 35")).toBeTruthy();
});

test("a failed load says so instead of saying there is nothing", async () => {
  fail = true;
  renderWithProviders(<TooltipProvider><Upcoming /></TooltipProvider>);
  expect(await screen.findByRole("button", { name: "Try again" })).toBeTruthy();
  expect(screen.queryByText(/No upcoming releases/)).toBeNull();
});

test("asks for no end date, which would leave out releases that only have a year", async () => {
  renderWithProviders(<TooltipProvider><Upcoming /></TooltipProvider>);
  await screen.findAllByText("Record 1");
  const asked = vi.mocked(fetch).mock.calls.map(([url]) => String(url))
    .filter((url) => url.startsWith("/api/upcoming/releases"));
  expect(asked.length).toBeGreaterThan(0);
  expect(asked.filter((url) => url.includes("to="))).toEqual([]);
});
