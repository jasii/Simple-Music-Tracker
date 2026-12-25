import { describe, expect, it } from "vitest";
import cases from "./titleKey.cases.json";
import { titleKey } from "./titleKey";

// The same table tests app/exclusives._track_key (tests/test_discover_rescrape.py).
describe("titleKey", () => {
  it.each(cases.same)("drops the credit from %s", (title, plain) => {
    expect(titleKey(title)).toBe(titleKey(plain));
  });

  it.each(cases.whole)("keeps the whole of %s", (title, key) => {
    expect(titleKey(title)).toBe(key);
  });
});
