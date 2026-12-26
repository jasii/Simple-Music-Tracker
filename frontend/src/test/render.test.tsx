import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useLocation } from "react-router";
import { expect, test, vi } from "vitest";
import { useNav } from "../nav";
import { renderWithProviders } from "./render";

function Probe() {
  useQueryClient();
  const [clicks, setClicks] = useState(0);
  const nav = useNav();
  const { pathname } = useLocation();
  return <button onClick={() => setClicks(clicks + 1)}>{`${pathname} ${!!nav.home_path} ${clicks}`}</button>;
}

test("gives a component the query client, router and nav", async () => {
  vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new TypeError("offline"))));
  renderWithProviders(<Probe />, { route: "/artists" });
  await userEvent.click(screen.getByRole("button"));
  expect(screen.getByRole("button").textContent).toBe("/artists true 1");
  vi.unstubAllGlobals();
});
