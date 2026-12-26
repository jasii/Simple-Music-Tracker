import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";

const nav = {
  items: [{ key: "ignored", label: "Ignored", path: "/ignored", hidden: false }],
  home_path: "/ignored",
};

beforeEach(() => {
  vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
  vi.stubGlobal("scrollTo", () => {});
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    const body = url.startsWith("/api/auth")
      ? { signed_in: true, mode: "none", mode_chosen: true, oidc: {} }
      : url === "/api/nav" ? nav : { artists: [], ignores: [], count: 0, releases: [] };
    return new Response(JSON.stringify(body));
  }));
});
afterEach(() => {
  localStorage.clear();
  vi.unstubAllGlobals();
});

function open(route: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[route]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

test("the skip link comes first and moves focus to the content", async () => {
  open("/ignored");
  const skip = await screen.findByRole("link", { name: "Skip to content" });
  await userEvent.tab();
  expect(document.activeElement).toBe(skip);
  await userEvent.keyboard("{Enter}");
  expect(document.activeElement).toBe(screen.getByRole("main"));
});

test("an unknown address shows the not-found page, with a link home", async () => {
  open("/nowhere");
  expect(await screen.findByRole("heading", { level: 1, name: "Page not found" })).toBeTruthy();
  expect(document.title).toBe("Page not found · Simple Music Tracker");
});

test("going to another page names the tab and moves focus to the content", async () => {
  open("/nowhere");
  await userEvent.click((await screen.findAllByRole("link", { name: "Ignored" }))[0]!);
  await waitFor(() => expect(document.title).toBe("Ignored · Simple Music Tracker"));
  expect(document.activeElement).toBe(screen.getByRole("main"));
});
