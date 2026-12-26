import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { renderWithProviders } from "../../test/render";
import { LibrarySources } from "./LibrarySources";

afterEach(() => vi.unstubAllGlobals());

// Radix measures its switches; jsdom can't.
class NoResize {
  observe() {}
  unobserve() {}
  disconnect() {}
}

const WARNING = "Found far fewer albums than last time, so nothing was removed.";
const CONFIRMED = "/api/plugins/library/filesystem/scan?confirm_removals=1";

function show(results: Record<string, { status: string; message: string }>) {
  vi.stubGlobal("ResizeObserver", NoResize);
  const library = (key: string, label: string) => ({
    kind: "library", key, label, description: "", enabled: true, enabled_setting: null,
    configured: true, config_fields: [], has_test: false, scannable: true, state: "idle",
  });
  const answers: Record<string, unknown> = {
    "/api/plugins?kind=library": { plugins: [library("filesystem", "Music folder"), library("plex", "Plex")] },
    "/api/scans": { running: false, current: null, queue: [], results },
  };
  const fetch = vi.fn(async (url: string, _init?: RequestInit) =>
    new Response(JSON.stringify(answers[url] ?? { state: "started" }), { status: 200 }));
  vi.stubGlobal("fetch", fetch);
  renderWithProviders(<LibrarySources get={() => ""} set={() => {}} flush={async () => {}} />);
  return fetch;
}

const scans = (fetch: ReturnType<typeof show>) =>
  fetch.mock.calls.filter(([url]) => url.includes("/scan?") || url.endsWith("/scan"));

test("removals the scan held back need a confirmation before anything is sent", async () => {
  const fetch = show({ filesystem: { status: "warning", message: WARNING } });
  const user = userEvent.setup();
  expect(await screen.findByText(WARNING)).toBeTruthy();

  await user.click(screen.getByRole("button", { name: "Remove them anyway" }));
  const dialog = screen.getByRole("alertdialog");
  expect(dialog.textContent).toContain("Music folder");
  expect(dialog.textContent).toContain("Your files are not touched.");
  await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(scans(fetch)).toEqual([]);

  await user.click(screen.getByRole("button", { name: "Remove them anyway" }));
  await user.click(screen.getByRole("button", { name: "Remove them" }));
  await waitFor(() => expect(scans(fetch)).toHaveLength(1));
  expect(scans(fetch)[0]![0]).toBe(CONFIRMED);
  expect(scans(fetch)[0]![1]?.method).toBe("POST");
});

test("an ordinary scan never confirms removals", async () => {
  const fetch = show({ filesystem: { status: "warning", message: WARNING } });
  await userEvent.setup().click((await screen.findAllByRole("button", { name: "Scan now" }))[0]!);
  await waitFor(() => expect(scans(fetch)).toHaveLength(1));
  expect(scans(fetch)[0]![0]).not.toContain("confirm_removals");
});

test("only the music folder offers to remove them anyway", async () => {
  show({ plex: { status: "warning", message: WARNING } });
  expect(await screen.findByText(WARNING)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Remove them anyway" })).toBeNull();
});

test("a scan that ended well shows no warning", async () => {
  show({
    filesystem: { status: "ok", message: "All fine." },
    plex: { status: "warning", message: WARNING },
  });
  // The other library's warning shows that the results have arrived.
  expect(await screen.findByText(WARNING)).toBeTruthy();
  expect(screen.queryByText("All fine.")).toBeNull();
});
