import { cleanup, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { Toaster } from "../components/ui/sonner";
import { TooltipProvider } from "../components/ui/tooltip";
import { renderWithProviders } from "../test/render";
import Following from "./Following";

let server: { id: number; name: string; subscription: string }[];
let writes: { url: string; state: string }[];
let failWrites: boolean;
let failReleases: boolean;

beforeEach(() => {
  server = [
    { id: 1, name: "Air", subscription: "subscribed" },
    { id: 2, name: "Blur", subscription: "notify" },
    { id: 3, name: "Can", subscription: "subscribed" },
  ];
  writes = [];
  failWrites = false;
  failReleases = false;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
      if (init?.method === "POST") {
        const state = JSON.parse(String(init.body)).state;
        writes.push({ url, state });
        if (failWrites) return json({ error: "disk full" }, 500);
        const id = Number(url.split("/")[3]);
        server = server.map((a) => (a.id === id ? { ...a, subscription: state } : a));
        return json({ id, subscription: state });
      }
      if (url === "/api/subscriptions") return json({ artists: server.filter((a) => a.subscription !== "none") });
      if (url.startsWith("/api/upcoming")) {
        return failReleases ? json({ error: "down" }, 500) : json({ releases: [] });
      }
      return json({ items: [] });
    }),
  );
});

afterEach(() => {
  cleanup();
  toast.dismiss();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const show = () =>
  renderWithProviders(
    <TooltipProvider>
      <Following />
    </TooltipProvider>,
    { route: "/following" },
  );
const names = () => screen.queryAllByRole("link").map((a) => a.textContent).filter((t) => /^(Air|Blur|Can)$/.test(t!));

test("undo after an unfollow brings back both the follow and notify", async () => {
  const user = userEvent.setup();
  renderWithProviders(<Toaster />);
  show();
  await user.click(await screen.findByRole("button", { name: "Unfollow Blur" }));
  await waitFor(() => expect(names()).toEqual(["Air", "Can"]));
  await screen.findByText("Unfollowed Blur");
  await user.click(screen.getByRole("button", { name: "Undo" }));
  await waitFor(() => expect(names()).toEqual(["Air", "Blur", "Can"]));
  await waitFor(() => expect(writes.map((w) => w.state)).toEqual(["none", "notify"]));
  expect(screen.getByRole("button", { name: "Stop notifying for Blur" })).toBeTruthy();
});

test("a failed unfollow puts the row back where it was", async () => {
  const error = vi.spyOn(toast, "error");
  const user = userEvent.setup();
  show();
  await screen.findByRole("button", { name: "Unfollow Blur" });
  failWrites = true;
  await user.click(screen.getByRole("button", { name: "Unfollow Blur" }));
  await waitFor(() => expect(error).toHaveBeenCalledWith("Couldn't unfollow Blur", { description: "disk full" }));
  expect(names()).toEqual(["Air", "Blur", "Can"]);
});

test("releases that didn't load are not reported as none", async () => {
  failReleases = true;
  show();
  await screen.findByText("Couldn't load upcoming releases.", undefined, { timeout: 4000 });
  expect(screen.queryByText("No upcoming release")).toBeNull();
});
