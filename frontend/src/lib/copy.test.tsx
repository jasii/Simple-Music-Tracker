import { afterEach, expect, test, vi } from "vitest";
import { copyText } from "./copy";

afterEach(() => vi.unstubAllGlobals());

function environment(secure: boolean, writeText?: (t: string) => Promise<void>) {
  vi.stubGlobal("isSecureContext", secure);
  vi.stubGlobal("navigator", writeText ? { clipboard: { writeText } } : {});
}

test("uses the clipboard API on a secure page", async () => {
  const writeText = vi.fn(async () => {});
  environment(true, writeText);
  expect(await copyText("abc")).toBe(true);
  expect(writeText).toHaveBeenCalledWith("abc");
});

test.each([true, false])("falls back without a clipboard (copy command answers %s)", async (works) => {
  environment(false);
  let copied = "";
  document.execCommand = vi.fn(() => {
    copied = document.querySelector("textarea")!.value;
    return works;
  });
  expect(await copyText("abc")).toBe(works);
  expect(copied).toBe("abc");
  expect(document.querySelector("textarea")).toBeNull();
});
