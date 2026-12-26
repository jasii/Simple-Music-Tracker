import { screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { renderWithProviders } from "../test/render";
import { ArtworkReviewDialog } from "./ArtworkReview";

afterEach(() => vi.unstubAllGlobals());

test("does not say there are no artists left while still loading", () => {
  vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
  renderWithProviders(<ArtworkReviewDialog open onOpenChange={() => {}} />);
  expect(screen.queryByText(/No artists left/)).toBeNull();
});

test("says why the list could not load", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 500 })));
  renderWithProviders(<ArtworkReviewDialog open onOpenChange={() => {}} />);
  expect((await screen.findByRole("alert")).textContent).toContain("500");
  expect(screen.queryByText(/No artists left/)).toBeNull();
});
