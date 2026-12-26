import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { renderWithProviders } from "../test/render";
import { PreviewPlayerProvider } from "./PreviewPlayer";
import { SavedReleases } from "./WantedList";

const item = {
  id: 1, artist: "Band", album: "Record", mbid: null, release_date: "2020-01-01", image: null,
  added_at: 1, notified_at: null, grabbed_at: null, attempts: 1,
  next_attempt_at: 4102444800, last_error: "Discord: 500",
};
let status = 200;
let loadStatus = 200;

beforeEach(() => {
  status = 200;
  loadStatus = 200;
  vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/wishlist") {
      if (init?.method === "DELETE") return new Response(JSON.stringify({ removed: true }), { status });
      return new Response(JSON.stringify({ items: [item], autograb: false }), { status: loadStatus });
    }
    return new Response(JSON.stringify({ plugins: [], links: [] }));
  }));
});
afterEach(() => vi.unstubAllGlobals());

const open = () =>
  renderWithProviders(
    <PreviewPlayerProvider>
      <SavedReleases />
    </PreviewPlayerProvider>,
  );

test("shows why the last try failed and when the next one is", async () => {
  open();
  expect((await screen.findByText(/Discord: 500/)).textContent).toContain("next try");
});

test("a failed load does not say nothing is wanted", async () => {
  loadStatus = 500;
  open();
  await screen.findByRole("alert");
  expect(screen.queryByText(/Nothing wanted/)).toBeNull();
});

test("a removal that fails puts the album back", async () => {
  status = 500;
  open();
  await userEvent.click(await screen.findByRole("button", { name: "Remove Record" }));
  await waitFor(() => expect(screen.getByText("Record")).toBeTruthy());
});
