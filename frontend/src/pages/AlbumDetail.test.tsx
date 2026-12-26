import { cleanup, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { PreviewPlayerProvider } from "../components/PreviewPlayer";
import { Toaster } from "../components/ui/sonner";
import { TooltipProvider } from "../components/ui/tooltip";
import { renderWithProviders } from "../test/render";
import AlbumDetail from "./AlbumDetail";

let subscription: string;
let writes: string[];
let failAlbum: boolean;

beforeEach(() => {
  subscription = "notify";
  writes = [];
  failAlbum = false;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
      if (url === "/api/artists/track-by-name") {
        subscription = JSON.parse(String(init!.body)).state;
        writes.push(subscription);
        return json({ id: 1, subscription });
      }
      if (url.startsWith("/api/album?")) {
        if (failAlbum) return json({ error: "no sources" }, 500);
        return json({
          artist: "Blur", title: "13", tracks: [], artist_id: 1,
          following: subscription !== "none", subscription,
        });
      }
      return json({ items: [], plugins: [], links: [] });
    }),
  );
});

afterEach(() => {
  cleanup();
  toast.dismiss();
  vi.unstubAllGlobals();
});

const show = (route = "/album?artist=Blur&title=13") =>
  renderWithProviders(
    <TooltipProvider>
      <PreviewPlayerProvider>
        <AlbumDetail />
      </PreviewPlayerProvider>
      <Toaster />
    </TooltipProvider>,
    { route },
  );

test("undo after an unfollow restores notify", async () => {
  const user = userEvent.setup();
  show();
  await user.click(await screen.findByRole("button", { name: "Unfollow Blur" }));
  await screen.findByText("Unfollowed Blur");
  await user.click(screen.getByRole("button", { name: "Undo" }));
  await screen.findByRole("button", { name: "Stop notifying for Blur" });
  await waitFor(() => expect(writes).toEqual(["none", "notify"]));
});

test("a failed load offers a retry instead of loading for ever", async () => {
  failAlbum = true;
  const user = userEvent.setup();
  show();
  await screen.findByText("Couldn't load the tracklist.", undefined, { timeout: 4000 });
  failAlbum = false;
  await user.click(screen.getByRole("button", { name: "Try again" }));
  await screen.findByText("Tracklist not available yet.");
});

test("an address naming no album says so", () => {
  show("/album");
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Album not found");
  expect(document.title).toBe("Album not found · Simple Music Tracker");
});
