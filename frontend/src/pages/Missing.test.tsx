import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useLocation, useNavigate } from "react-router";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { PreviewPlayerProvider } from "../components/PreviewPlayer";
import { renderWithProviders } from "../test/render";
import { TooltipProvider } from "../components/ui/tooltip";
import Missing from "./Missing";

const gaps = {
  rows: [{
    artist_id: 1, artist: "Band", title: "Record", type: "album", release_date: "2020-01-01",
    year: "2020", mbid: "m1", image_url: null,
  }],
  total: 38214, filtered: 19641, missing_total: 38214, incomplete_total: 2,
  computed_at: 1, grab_ready: true, rebuilding: false,
};
let failGaps = false;
let requested: string[] = [];

beforeEach(() => {
  failGaps = false;
  requested = [];
  vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    requested.push(url);
    if (url.startsWith("/api/library/")) {
      if (failGaps) return new Response(JSON.stringify({ error: "database is locked" }), { status: 500 });
      return new Response(JSON.stringify(gaps));
    }
    return new Response(JSON.stringify({ items: [], autograb: false, jobs: [], plugins: [], links: [] }));
  }));
});
afterEach(() => vi.unstubAllGlobals());

let location = "";
function Probe() {
  const loc = useLocation();
  const navigate = useNavigate();
  location = loc.pathname + loc.search;
  return <button onClick={() => navigate(-1)}>back</button>;
}

function open(route = "/missing") {
  return renderWithProviders(
    <TooltipProvider>
      <PreviewPlayerProvider>
        <Missing />
        <Probe />
      </PreviewPlayerProvider>
    </TooltipProvider>,
    { route },
  );
}

const selected = () => screen.getByRole("tab", { selected: true }).textContent;

describe("Missing", () => {
  test("the tab comes from the address, so a reload keeps it", async () => {
    open("/missing?tab=incomplete");
    expect(selected()).toContain("Incomplete");
    await screen.findByText("Record");
    expect(requested.some((u) => u.startsWith("/api/library/incomplete"))).toBe(true);
  });

  test("the stored tab is only the first default, and Back returns to the previous tab", async () => {
    localStorage.setItem("missingTab", "incomplete");
    open();
    await waitFor(() => expect(location).toContain("tab=incomplete"));
    await userEvent.click(screen.getByRole("tab", { name: /Downloads/ }));
    expect(location).toContain("tab=downloads");
    await userEvent.click(screen.getByText("back"));
    await waitFor(() => expect(selected()).toContain("Incomplete"));
  });

  test("shows both counts with separators and clears the filters", async () => {
    open("/missing?tab=missing&q=zzz&types=album");
    await screen.findByText(/19,641 of 38,214 shown/);
    const input = screen.getByRole("searchbox", { name: "Filter by artist or album" }) as HTMLInputElement;
    expect(input.value).toBe("zzz");
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(input.value).toBe("");
    expect(location).not.toContain("q=");
    expect(location).not.toContain("types=");
    expect(screen.queryByRole("button", { name: "Clear filters" })).toBeNull();
  });

  test("typing puts the filter in the address", async () => {
    open("/missing?tab=missing");
    await userEvent.type(screen.getByRole("searchbox"), "abc");
    await waitFor(() => expect(location).toContain("q=abc"));
  });

  test("a failed load says so, not that nothing is missing", async () => {
    failGaps = true;
    open();
    expect((await screen.findByRole("alert")).textContent).toContain("database is locked");
    expect(screen.queryByText(/Nothing missing/)).toBeNull();
    failGaps = false;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await screen.findByText("Record");
  });
});
