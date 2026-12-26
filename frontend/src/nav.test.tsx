import { screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { NAV_STORAGE_KEY, useNavItems, useNavLoaded } from "./nav";
import { renderWithProviders } from "./test/render";
import type { NavConfig } from "./types";

const config = (...labels: string[]) =>
  ({
    items: labels.map((label) => ({ key: label, label, path: `/${label}`, hidden: false })),
    home_path: `/${labels[0]}`,
  }) as unknown as NavConfig;

function Probe() {
  const items = useNavItems();
  return <p>{`${items?.map((i) => i.label).join() ?? "unknown"} ${useNavLoaded()}`}</p>;
}

const answer = (body: unknown) =>
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body))));

afterEach(() => {
  localStorage.clear();
  vi.unstubAllGlobals();
});

test("starts from the stored order, then takes and keeps the server's", async () => {
  localStorage.setItem(NAV_STORAGE_KEY, JSON.stringify(config("b", "a")));
  answer(config("a", "b"));
  renderWithProviders(<Probe />);
  expect(screen.getByRole("paragraph").textContent).toBe("b,a false");
  await waitFor(() => expect(screen.getByRole("paragraph").textContent).toBe("a,b true"));
  expect(localStorage.getItem(NAV_STORAGE_KEY)).toBe(JSON.stringify(config("a", "b")));
});

test("with nothing stored the order is unknown until the answer", async () => {
  answer(config("a"));
  renderWithProviders(<Probe />);
  expect(screen.getByRole("paragraph").textContent).toBe("unknown false");
  await waitFor(() => expect(screen.getByRole("paragraph").textContent).toBe("a true"));
});

test("uses the built-in order only when the request fails", async () => {
  vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new TypeError("offline"))));
  renderWithProviders(<Probe />);
  await waitFor(() => expect(screen.getByRole("paragraph").textContent).toMatch(/^Upcoming,.* true$/));
});

test("a failed request keeps the stored order", async () => {
  localStorage.setItem(NAV_STORAGE_KEY, JSON.stringify(config("b", "a")));
  vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new TypeError("offline"))));
  renderWithProviders(<Probe />);
  await waitFor(() => expect(screen.getByRole("paragraph").textContent).toBe("b,a true"));
});
