import { render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { ErrorBoundary } from "./ErrorBoundary";

afterEach(() => vi.restoreAllMocks());

function show(message: string) {
  vi.spyOn(console, "error").mockImplementation(() => {});
  const Broken = () => { throw new Error(message); };
  render(<ErrorBoundary><Broken /></ErrorBoundary>);
}

test("page code that didn't download offers another try, without the raw error", () => {
  show("Failed to fetch dynamically imported module: http://smt/assets/Missing.js");
  expect(screen.getByRole("heading", { level: 1, name: "Couldn't load this page" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  expect(screen.queryByText(/dynamically imported/)).toBeNull();
});

test("a page that breaks shows its error", () => {
  show("x is undefined");
  expect(screen.getByRole("heading", { level: 1, name: "This page hit a problem" })).toBeTruthy();
  expect(screen.getByText("x is undefined")).toBeTruthy();
});
