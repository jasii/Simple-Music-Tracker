import { act, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "../lib/apiError";
import { renderWithProviders } from "../test/render";
import { PageState, type PageQuery } from "./PageState";

beforeEach(() => vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new TypeError("offline")))));
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function show(query: Partial<PageQuery<string[]>>) {
  const full = { data: undefined, error: null, isError: false, refetch: vi.fn(), ...query };
  renderWithProviders(
    <PageState query={full} empty={<p>Nothing here</p>} skeleton={<p>bones</p>} notFound={{ title: "Artist not found" }}>
      {(data) => <p>{data.join(",")}</p>}
    </PageState>,
  );
  return full;
}

test("shows the skeleton only once a load takes longer than 150 ms", () => {
  vi.useFakeTimers();
  show({});
  expect(screen.queryByText("bones")).toBeNull();
  act(() => void vi.advanceTimersByTime(150));
  expect(screen.getByText("bones").closest("[aria-busy='true']")).not.toBeNull();
  expect(screen.queryByText("Nothing here")).toBeNull();
});

test("a failed load says why and can be tried again, and is not empty", async () => {
  const query = show({ error: new ApiError("Can't reach the server.", 0), isError: true });
  expect(screen.getByRole("alert").textContent).toContain("Can't reach the server.");
  expect(screen.queryByText("Nothing here")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(query.refetch).toHaveBeenCalledOnce();
});

test("a 404 is a heading and a link back", () => {
  show({ error: new ApiError("No such artist.", 404), isError: true });
  expect(screen.getByRole("heading", { level: 1, name: "Artist not found" })).toBeTruthy();
  expect(screen.getByRole("link").getAttribute("href")).toBe("/");
  expect(screen.queryByRole("button")).toBeNull();
});

test("an empty answer shows the empty state", () => {
  show({ data: [] });
  expect(screen.getByText("Nothing here")).toBeTruthy();
});

test("an answer with something in it shows it", () => {
  show({ data: ["a", "b"] });
  expect(screen.getByText("a,b")).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
});

test("a failed refresh keeps the data and offers another try", async () => {
  const query = show({ data: ["a"], error: new ApiError("No.", 500), isError: true });
  expect(screen.getByText("a")).toBeTruthy();
  expect(screen.getByRole("alert").textContent).toContain("Couldn't refresh.");
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(query.refetch).toHaveBeenCalledOnce();
});

test("the error title is the page's h1 where the data would have supplied it", () => {
  renderWithProviders(
    <PageState
      query={{ data: undefined, error: new ApiError("No.", 500), isError: true, refetch: vi.fn() }}
      empty={null}
      errorTitle="Couldn't load this artist."
      errorIsHeading
    >
      {null}
    </PageState>,
  );
  expect(screen.getByRole("heading", { level: 1, name: "Couldn't load this artist." })).toBeTruthy();
});
