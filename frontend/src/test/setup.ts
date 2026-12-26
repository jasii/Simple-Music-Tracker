import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Newer Node has a localStorage global of its own (unset without a file to keep
// it in) that hides jsdom's, so give tests one in memory.
function memoryStorage(): Storage {
  const map = new Map<string, string>();
  return {
    get length() {
      return map.size;
    },
    key: (i) => [...map.keys()][i] ?? null,
    getItem: (k) => map.get(k) ?? null,
    setItem: (k, v) => void map.set(k, String(v)),
    removeItem: (k) => void map.delete(k),
    clear: () => map.clear(),
  };
}
for (const name of ["localStorage", "sessionStorage"]) {
  Object.defineProperty(globalThis, name, { configurable: true, value: memoryStorage() });
}

afterEach(() => {
  cleanup();
  localStorage.clear();
  sessionStorage.clear();
});
