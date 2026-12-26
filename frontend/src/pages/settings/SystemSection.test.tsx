import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { renderWithProviders } from "../../test/render";
import { SystemSection } from "./SystemSection";

afterEach(() => vi.unstubAllGlobals());

// Radix measures its checkboxes and switches; jsdom can't.
class NoResize {
  observe() {}
  unobserve() {}
  disconnect() {}
}

// Nothing here needs an answer, and the About pane can't read an empty one.
function stubFetch() {
  vi.stubGlobal("ResizeObserver", NoResize);
  const fetch = vi.fn(async (url: string) =>
    new Response("{}", { status: url === "/api/system" ? 500 : 200 }));
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

const SETTINGS = "Settings";
const ARTISTS = "Artist information";
const LISTS = "Lists (Wanted, ignores, not interested, matches)";
const ARTWORK = "Artwork";

test.each([
  [[LISTS, ARTWORK], "This replaces your artists and settings. Your Wanted list stays."],
  [[ARTISTS, ARTWORK], "This replaces your settings. The backup's Wanted list and other lists are added to yours."],
  [[SETTINGS, ARTISTS, LISTS], "The backup's artwork is added to yours. Your Wanted list stays."],
])("the import dialog says what happens without %s", async (unticked, text) => {
  const fetch = stubFetch();
  renderWithProviders(<SystemSection get={() => ""} set={() => {}} />);
  const user = userEvent.setup();
  await user.upload(screen.getByLabelText("Restore from a backup file"), new File(["x"], "mine.zip"));
  for (const name of unticked) {
    // The second of each pair of ticks belongs to the import.
    await user.click(screen.getAllByRole("checkbox", { name })[1]!);
  }
  await user.click(screen.getByRole("button", { name: "Import & replace" }));
  const dialog = screen.getByRole("alertdialog");
  expect(dialog.textContent).toContain("mine.zip");
  expect(dialog.textContent).toContain(text);
  await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(fetch).not.toHaveBeenCalledWith("/api/import", expect.anything());
});

test("nothing is asked or sent with no section ticked", async () => {
  stubFetch();
  renderWithProviders(<SystemSection get={() => ""} set={() => {}} />);
  const user = userEvent.setup();
  await user.upload(screen.getByLabelText("Restore from a backup file"), new File(["x"], "mine.zip"));
  for (const name of [SETTINGS, ARTISTS, LISTS, ARTWORK]) {
    await user.click(screen.getAllByRole("checkbox", { name })[1]!);
  }
  await user.click(screen.getByRole("button", { name: "Import & replace" }));
  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(screen.getByText("Pick at least one section.")).toBeTruthy();
});
