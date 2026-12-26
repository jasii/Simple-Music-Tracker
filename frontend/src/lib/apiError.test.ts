import { afterEach, expect, test, vi } from "vitest";
import { api } from "../api";
import { ApiError } from "./apiError";

afterEach(() => vi.unstubAllGlobals());

function answer(status: number, body: string) {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(body, { status })));
}

async function failure(call: () => Promise<unknown>): Promise<ApiError> {
  const err = await call().then(() => null, (e: unknown) => e);
  expect(err).toBeInstanceOf(ApiError);
  return err as ApiError;
}

test("500 with JSON carries the server's text", async () => {
  answer(500, JSON.stringify({ error: "internal error" }));
  const err = await failure(() => api.setIgnore(1, true));
  expect([err.status, err.message]).toEqual([500, "internal error"]);
});

test("500 with HTML gets a plain message", async () => {
  answer(500, "<html>Internal Server Error</html>");
  const err = await failure(() => api.setIgnore(1, true));
  expect(err.message).toBe("The server could not do that (500).");
  expect(err.body).toBeUndefined();
});

test("409 keeps its body", async () => {
  answer(409, JSON.stringify({ error: "that scan is already running or queued", state: "queued" }));
  const err = await failure(() => api.scan(true));
  expect(err.status).toBe(409);
  expect(err.body.state).toBe("queued");
});

test("a failure that only has a message uses it", async () => {
  answer(404, JSON.stringify({ ok: false, message: "unknown plugin" }));
  expect((await failure(() => api.pluginTest("library", "x"))).message).toBe("unknown plugin");
});

test("network failure", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
  const err = await failure(() => api.stats());
  expect([err.status, err.message]).toEqual([0, "Can't reach the server."]);
});

test.each([
  ["get", () => api.stats()],
  ["delete", () => api.removeDiscoverIgnore(1)],
  ["markHeard", () => api.markHeard("a", "b")],
  ["wishlistRemove", () => api.wishlistRemove("a", "b")],
])("%s throws on a refusal", async (_name, call) => {
  answer(500, "{}");
  await failure(call);
});

test("a success answers with the body", async () => {
  answer(200, JSON.stringify({ removed: true }));
  await expect(api.wishlistRemove("a", "b")).resolves.toEqual({ removed: true });
});
