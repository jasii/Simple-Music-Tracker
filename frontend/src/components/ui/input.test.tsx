import { render } from "@testing-library/react";
import { createRef } from "react";
import { expect, test } from "vitest";
import { Input } from "./input";

test("hands its field to a ref", () => {
  const ref = createRef<HTMLInputElement>();
  render(<Input ref={ref} defaultValue="https://example.test/feed" />);
  ref.current!.select();
  expect(ref.current!.selectionEnd).toBe("https://example.test/feed".length);
});
