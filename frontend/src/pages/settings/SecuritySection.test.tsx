import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { afterEach, expect, test, vi } from "vitest";
import { renderWithProviders } from "../../test/render";
import { SecuritySection } from "./SecuritySection";

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
afterEach(() => vi.unstubAllGlobals());

test("a token that could not be deleted says so and stays listed", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === "DELETE") return new Response('{"error":"disk full"}', { status: 500 });
    if (url === "/api/auth/state") {
      return new Response(JSON.stringify({ mode: "none", accounts: 1, method: null, oidc: {} }));
    }
    if (url === "/api/auth/tokens") {
      return new Response(JSON.stringify({ tokens: [{ id: 1, name: "Home", created_at: 1, last_used_at: null }] }));
    }
    return new Response("{}");
  }));
  renderWithProviders(<SecuritySection get={() => ""} set={() => {}} flush={async () => {}} />);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Delete Home" }));
  const dialog = screen.getByRole("alertdialog");
  expect(dialog.textContent).toContain("Home");
  await user.click(within(dialog).getByRole("button", { name: "Delete token" }));
  await waitFor(() =>
    expect(toast.error).toHaveBeenCalledWith("Couldn't delete the token", { description: "disk full" }));
  expect(screen.getByRole("button", { name: "Delete Home" })).toBeTruthy();
});
