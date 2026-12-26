import { toast } from "sonner";
import { expect, test, vi } from "vitest";
import { optimistic } from "./optimistic";

vi.mock("sonner", () => ({ toast: { error: vi.fn() } }));

function change(request: () => Promise<unknown>) {
  let value = "old";
  const done = optimistic({
    apply: () => { value = "new"; return () => { value = "old"; }; },
    request,
    error: "Couldn't save",
  });
  return { done, value: () => value };
}

test("keeps the change when the request works", async () => {
  const c = change(async () => ({}));
  expect(c.value()).toBe("new");
  expect(await c.done).toBe(true);
  expect(c.value()).toBe("new");
  expect(toast.error).not.toHaveBeenCalled();
});

test("rolls back and says why when it fails", async () => {
  const c = change(async () => { throw new Error("Can't reach the server."); });
  expect(await c.done).toBe(false);
  expect(c.value()).toBe("old");
  expect(toast.error).toHaveBeenCalledWith("Couldn't save", { description: "Can't reach the server." });
});
