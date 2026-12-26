import { act, cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { MergeSelectedDialog } from "../components/MergeSelected";
import { TooltipProvider } from "../components/ui/tooltip";
import { renderWithProviders } from "../test/render";
import Artists from "./Artists";

const artist = (id: number, name: string, extra = {}) => ({
  id,
  name,
  subscription: "none",
  monitor_types: "album",
  track_count: 3,
  ignored: 0,
  ...extra,
});

type Answer = { status?: number; body: unknown };
let routes: Record<string, () => Answer>;
let calls: string[];

beforeEach(() => {
  calls = [];
  const page = { artists: [artist(1, "Radiohead")], ids: [1], total: 1, page: 0 };
  routes = {
    "GET /api/artists": () => ({ body: page }),
    "GET /api/stats": () => ({ body: { visible: 1, following: 0, upcoming_month: 0, ignored: 0 } }),
    "GET /api/scan/status": () => ({ body: { running: false } }),
    "GET /api/refresh/status": () => ({ body: { running: false } }),
    "GET /api/artists/duplicates": () => ({ body: { groups: [], dismissed: 0 } }),
    "GET /api/artwork/review": () => ({ body: { ready: false, total: 0, dismissed: 0, artists: [] } }),
    "GET /api/nav": () => ({ body: { items: [] } }),
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const key = `${init?.method ?? "GET"} ${url.split("?")[0]}`;
      calls.push(key);
      const { status = 200, body } = routes[key]?.() ?? { status: 404, body: {} };
      return new Response(JSON.stringify(body), { status });
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const show = () =>
  renderWithProviders(
    <TooltipProvider>
      <Artists />
    </TooltipProvider>,
    { route: "/artists" },
  );
const count = (key: string) => calls.filter((c) => c === key).length;

test("a follow the server refuses is rolled back and reported", async () => {
  const error = vi.spyOn(toast, "error");
  let release!: () => void;
  const held = new Promise<void>((resolve) => (release = resolve));
  const real = fetch;
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    if (init?.method === "POST") await held;
    return real(url, init);
  });
  routes["POST /api/artists/1/subscription"] = () => ({ status: 500, body: { error: "disk full" } });
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Follow Radiohead" }));
  expect(await screen.findByRole("button", { name: "Unfollow Radiohead" })).toBeTruthy();
  act(() => release());
  expect(await screen.findByRole("button", { name: "Follow Radiohead" })).toBeTruthy();
  expect(error).toHaveBeenCalledWith("Couldn't follow Radiohead", { description: "disk full" });
});

test("a list that fails to load says so and can be tried again", async () => {
  const good = routes["GET /api/artists"];
  routes["GET /api/artists"] = () => ({ status: 500, body: { error: "database is locked" } });
  show();
  expect((await screen.findByRole("alert")).textContent).toContain("database is locked");
  expect(screen.queryByText(/No artists/)).toBeNull();
  routes["GET /api/artists"] = good;
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("link", { name: "Radiohead" })).toBeTruthy();
});

test("polling a scan goes on after a failure and stops when the page is left", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let polls = 0;
  routes["GET /api/scan/status"] = () => {
    polls += 1;
    if (polls === 2) return { status: 500, body: { error: "busy" } };
    return { body: { running: true, mode: "full", files_seen: polls, artists_found: 1, state: "running" } };
  };
  const view = show();
  await screen.findByText(/1 files seen/);
  for (let i = 0; i < 4; i++) await act(() => vi.advanceTimersByTimeAsync(1100));
  expect(screen.getByText(/[3-9] files seen/)).toBeTruthy();

  view.unmount();
  const after = count("GET /api/scan/status");
  await act(() => vi.advanceTimersByTimeAsync(10_000));
  expect(count("GET /api/scan/status")).toBe(after);
});

test("a finished scan stops the spinner", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let polls = 0;
  routes["GET /api/scan/status"] = () => ({
    body: ++polls === 1
      ? { running: true, mode: "full", files_seen: 1, artists_found: 1 }
      : { running: false, message: "done" },
  });
  const view = show();
  await screen.findByText(/1 files seen/);
  await act(() => vi.advanceTimersByTimeAsync(1100));
  expect(await screen.findByText("Scan finished: done")).toBeTruthy();
  expect(view.container.querySelector(".motion-safe\\:animate-spin")).toBeNull();
});

test("adding an artist you already follow says so", async () => {
  routes["POST /api/artists/add"] = () => ({
    body: { name: "Radiohead", created: false, status: "already" },
  });
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Add artist" }));
  await userEvent.type(screen.getByRole("textbox", { name: "MusicBrainz link or ID" }), "abc{Enter}");
  expect(await screen.findByText("You already follow Radiohead.")).toBeTruthy();
});

test("a refetch while the merge dialog is open keeps the chosen artist", async () => {
  let tracks = 9;
  routes["GET /api/artists/1"] = () => ({ body: artist(1, "Big", { track_count: tracks }) });
  routes["GET /api/artists/2"] = () => ({ body: artist(2, "Small", { track_count: 1 }) });
  const { client } = renderWithProviders(
    <MergeSelectedDialog open onOpenChange={() => {}} ids={[1, 2]} onMerged={() => {}} />,
  );
  const dialog = await screen.findByRole("dialog");
  await userEvent.click(await within(dialog).findByRole("radio", { name: /Small/ }));
  expect(dialog.textContent).toContain("“Big” will be merged into “Small”. This cannot be undone.");

  tracks = 12;
  await act(() => client.invalidateQueries({ queryKey: ["artist"] }));
  await waitFor(() => expect(dialog.textContent).toContain("12 tracks"));
  expect(within(dialog).getByRole("radio", { name: /Small/ }).getAttribute("aria-checked")).toBe("true");
});
