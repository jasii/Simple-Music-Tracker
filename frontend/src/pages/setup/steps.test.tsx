import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { renderWithProviders } from "../../test/render";
import { SERVICE_STEPS } from "./steps";

afterEach(() => vi.unstubAllGlobals());

async function restore(warnings: string[]) {
  vi.stubGlobal("fetch", vi.fn(async (url: string) =>
    new Response(JSON.stringify(url === "/api/import"
      ? { ok: true, imported: { artists: 3, settings: 5 }, warnings }
      : url === "/api/settings" ? {} : { plugins: [], queue: [], results: {} }), { status: 200 })));
  const finish = vi.fn(async () => {});
  const Library = SERVICE_STEPS.library!;
  renderWithProviders(<Library next={async () => {}} finish={finish} />);
  const user = userEvent.setup();
  await user.click(screen.getByText(/Restore a backup instead/));
  await user.upload(screen.getByLabelText("Backup file"), new File(["x"], "mine.zip"));
  await user.click(screen.getByRole("button", { name: "Restore" }));
  return { finish, user };
}

test("a clean restore finishes setup by itself", async () => {
  const { finish } = await restore([]);
  await waitFor(() => expect(finish).toHaveBeenCalledTimes(1));
});

test("restore warnings stay on screen until setup is finished by hand", async () => {
  const { finish, user } = await restore(["Set the music folder again."]);
  expect(await screen.findByText("Set the music folder again.")).toBeTruthy();
  expect(screen.getByText("Restored 3 artists and 5 settings.")).toBeTruthy();
  expect(finish).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Finish setup" }));
  expect(finish).toHaveBeenCalledTimes(1);
});
