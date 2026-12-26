import { act, cleanup, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes } from "react-router";
import { toast } from "sonner";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { TooltipProvider } from "../components/ui/tooltip";
import { renderWithProviders } from "../test/render";
import ArtistDetail from "./ArtistDetail";

const artist = (id: number, name: string) => ({
  id,
  name,
  mbid: "mb-" + id,
  subscription: "none",
  monitor_types: "album",
  track_count: 3,
  ignored: 0,
  genres: null,
  last_checked: "2026-11-14 21:05:01",
  releases: [],
});

const album = (title: string) => ({ title, mbid: "rg-" + title, release_date: "2001-05-01", primary_type: "album", owned: false });

type Answer = { status?: number; body: unknown; wait?: Promise<void> };
let routes: Record<string, () => Answer>;
let calls: { key: string; body: any }[];

beforeEach(() => {
  calls = [];
  routes = {
    "GET /api/artists/1": () => ({ body: artist(1, "Radiohead") }),
    "GET /api/artists/1/discography": () => ({
      body: { mbid: "mb-1", groups: { album: [album("Kid A"), album("Amnesiac")], ep: [], single: [] } },
    }),
    "GET /api/settings": () => ({ body: { show_unique_tags: "false" } }),
    "GET /api/wishlist": () => ({ body: { items: [] } }),
    "GET /api/nav": () => ({ body: { items: [] } }),
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const key = `${init?.method ?? "GET"} ${url.split("?")[0]}`;
      calls.push({ key, body: init?.body ? JSON.parse(String(init.body)) : undefined });
      const { status = 200, body, wait } = routes[key]?.() ?? { status: 404, body: { error: "no such thing" } };
      await wait;
      return new Response(JSON.stringify(body), { status });
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const show = (route = "/artist/1") =>
  renderWithProviders(
      <TooltipProvider>
        <Routes>
          <Route path="/artist/:id" element={<ArtistDetail />} />
        </Routes>
      </TooltipProvider>,
    { route },
  );
// Table cells are drawn anew on every render, so wait for the loads to finish
// before holding on to one.
async function loaded() {
  const { client } = show();
  await screen.findByRole("link", { name: "Kid A" });
  await waitFor(() => expect(client.isFetching()).toBe(0));
}
const posts = () => calls.filter((c) => c.key.startsWith("POST"));
const box = (name: string) => screen.getByRole("checkbox", { name });

test("an artist that does not exist is said to be not found", async () => {
  show("/artist/99999999");
  expect(await screen.findByRole("heading", { level: 1, name: "Artist not found" })).toBeTruthy();
  expect(screen.getByRole("link", { name: "All artists" })).toBeTruthy();
  cleanup();
  show("/artist/abc");
  expect(screen.getByRole("heading", { level: 1, name: "Artist not found" })).toBeTruthy();
});

test("a discography still being fetched says so and can be tried again", async () => {
  const good = routes["GET /api/artists/1/discography"]!;
  routes["GET /api/artists/1/discography"] = () => ({ status: 503, body: { error: "being fetched in the background" } });
  show();
  expect((await screen.findByRole("alert")).textContent).toContain("being fetched in the background");
  routes["GET /api/artists/1/discography"] = good;
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("link", { name: "Kid A" })).toBeTruthy();
});

test("bulk owned uses one request, and undo sends the opposite", async () => {
  const success = vi.spyOn(toast, "success");
  routes["POST /api/artists/1/albums/owned/bulk"] = () => ({ body: {} });
  await loaded();
  await userEvent.click(screen.getAllByRole("checkbox", { name: "Select all" })[0]!);
  await userEvent.click(screen.getByRole("button", { name: "Mark owned" }));
  await waitFor(() => expect(success).toHaveBeenCalled());
  const items = [
    { title: "Kid A", mbid: "rg-Kid A" },
    { title: "Amnesiac", mbid: "rg-Amnesiac" },
  ];
  expect(posts().map((c) => c.body)).toEqual([{ items, owned: true }]);
  const action = (success.mock.calls[0]![1] as any).action;
  act(() => action.onClick());
  await waitFor(() => expect(posts().map((c) => c.body)).toEqual([{ items, owned: true }, { items, owned: false }]));
});

test("an owned mark the server refuses is rolled back and reported", async () => {
  const error = vi.spyOn(toast, "error");
  let release!: () => void;
  const wait = new Promise<void>((resolve) => (release = resolve));
  routes["POST /api/artists/1/albums/owned"] = () => ({ status: 500, body: { error: "disk full" }, wait });
  await loaded();
  await userEvent.click(box("Mark Kid A owned"));
  expect(box("Mark Kid A not owned").getAttribute("aria-checked")).toBe("true");
  act(() => release());
  await waitFor(() => expect(box("Mark Kid A owned").getAttribute("aria-checked")).toBe("false"));
  expect(error).toHaveBeenCalledWith("Couldn't change Kid A", { description: "disk full" });
});

test("a comparison that answers late is ignored", async () => {
  let release!: () => void;
  const wait = new Promise<void>((resolve) => (release = resolve));
  routes["GET /api/artists"] = () => ({
    body: { artists: [artist(2, "Slow Band"), artist(3, "Quick Band")], total: 2, count: 2 },
  });
  routes["GET /api/artists/2"] = () => ({ body: artist(2, "Slow Band"), wait });
  routes["GET /api/artists/3"] = () => ({ body: artist(3, "Quick Band") });
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Tools" }));
  await userEvent.click(await screen.findByRole("menuitem", { name: /Match \/ merge artist/ }));
  await userEvent.type(await screen.findByRole("searchbox", { name: /to merge/ }), "band");
  await userEvent.click(await screen.findByRole("button", { name: /Slow Band/ }));
  await userEvent.click(screen.getByRole("button", { name: /Quick Band/ }));
  await screen.findByRole("radio", { name: "Quick Band" });
  await act(async () => release());
  expect(screen.queryByRole("radio", { name: "Slow Band" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Merge these" }));
  const confirm = await screen.findByRole("alertdialog", { name: "Merge Quick Band into Radiohead?" });
  expect(confirm.textContent).toContain("cannot be undone");
});
