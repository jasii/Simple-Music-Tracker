import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { renderWithProviders } from "../test/render";
import Login from "./Login";

afterEach(() => vi.unstubAllGlobals());

const NONE = /No sign-in method is turned on/;

test("a failed state request offers another try, not the 'no sign-in method' text", async () => {
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  let fail = true;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url !== "/api/auth/state" || fail) throw new TypeError("offline");
    return new Response(JSON.stringify({ mode: "local", signed_in: false, oidc: { enabled: false } }));
  }));
  renderWithProviders(<Login />, { route: "/login" });
  // useAuth retries twice before it gives up.
  const alert = await screen.findByRole("alert", {}, { timeout: 8000 });
  expect(alert.textContent).toContain("Can't reach the server.");
  expect(screen.queryByText(NONE)).toBeNull();
  expect(screen.getByText("Skip to content")).toBeTruthy();
  fail = false;
  await userEvent.click(screen.getByText("Try again"));
  expect(await screen.findByLabelText("Username")).toBeTruthy();
}, 15000);
