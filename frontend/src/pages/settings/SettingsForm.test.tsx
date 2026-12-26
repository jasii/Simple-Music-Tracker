import { act, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { renderWithProviders } from "../../test/render";
import { SaveStatus, SettingsGate } from "./SettingsGate";
import { useSettingsForm } from "./useSettingsForm";

afterEach(() => vi.unstubAllGlobals());

function Probe() {
  const form = useSettingsForm();
  return (
    <>
      <button onClick={() => form.set("early", "1")}>early</button>
      <SettingsGate form={form}>
        <input aria-label="Address" value={form.get("base_url")}
          onChange={(e) => form.set("base_url", e.target.value, { commit: "blur" })} />
      </SettingsGate>
      <SaveStatus form={form} />
    </>
  );
}

test("nothing is editable or saved before the load, and an address is saved on leaving it", async () => {
  let load!: (r: Response) => void;
  const posts: unknown[] = [];
  vi.stubGlobal("fetch", vi.fn((url: string, init?: RequestInit) => {
    if (url === "/api/nav") return Promise.reject(new TypeError("offline"));
    if (init?.method === "POST") {
      posts.push(JSON.parse(init.body as string));
      return Promise.resolve(new Response('{"updated":{}}'));
    }
    return new Promise<Response>((resolve) => { load = resolve; });
  }));
  renderWithProviders(<Probe />);
  const user = userEvent.setup();
  expect(screen.queryByRole("textbox")).toBeNull();
  await user.click(screen.getByText("early"));
  await act(async () => load(new Response('{"base_url":""}')));

  const field = screen.getByRole("textbox");
  await user.type(field, "http://music.lan");
  expect(posts).toEqual([]);
  await user.tab();
  expect(posts).toEqual([{ base_url: "http://music.lan" }]);
  expect(screen.getByRole("status").textContent).toBe("Saved");
});

test("a failed load offers another try", async () => {
  let fail = true;
  vi.stubGlobal("fetch", vi.fn(async () => {
    if (fail) throw new TypeError("offline");
    return new Response("{}");
  }));
  renderWithProviders(<Probe />);
  expect((await screen.findByRole("alert")).textContent).toContain("Can't reach the server.");
  fail = false;
  await userEvent.click(screen.getByText("Try again"));
  expect(await screen.findByRole("textbox")).toBeTruthy();
});
