import { toast } from "sonner";
import { afterEach, expect, test, vi } from "vitest";
import { signOut } from "./auth";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function answer(status: number, body: unknown) {
  const assign = vi.fn();
  vi.stubGlobal("window", { location: { assign } });
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body), { status })));
  return { assign, error: vi.spyOn(toast, "error").mockReturnValue("") };
}

test("signing out goes to the sign-in page", async () => {
  const { assign, error } = answer(200, { ok: true });
  await signOut();
  expect(assign).toHaveBeenCalledWith("/login");
  expect(error).not.toHaveBeenCalled();
});

test("a refused sign-out says so and stays", async () => {
  const { assign, error } = answer(500, { error: "Database is locked." });
  await signOut("https://sso.example.com/logout");
  expect(assign).not.toHaveBeenCalled();
  expect(error).toHaveBeenCalledWith("Couldn't sign out. You are still signed in.", { description: "Database is locked." });
});

test("a session that had already ended counts as signed out", async () => {
  const { assign } = answer(401, { error: "Sign in first." });
  await signOut();
  expect(assign).toHaveBeenCalledWith("/login");
});
