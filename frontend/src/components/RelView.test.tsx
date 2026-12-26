import { act, screen } from "@testing-library/react";
import { useState } from "react";
import { expect, test } from "vitest";
import { renderWithProviders } from "../test/render";
import { formatDate } from "../lib/format";
import { Agenda, Calendar } from "./RelView";

const today = new Date();
const day = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;

let rerender = () => {};
function Page() {
  const [n, setN] = useState(0);
  rerender = () => setN((v) => v + 1);
  return <Calendar items={[{ normalized_date: day, n }]} renderEvent={(_, k) => <span key={k} />} />;
}

test("a calendar day keeps focus when the page renders again", () => {
  renderWithProviders(<Page />);
  const find = () => document.querySelector<HTMLButtonElement>("button[data-day]:not([disabled])")!;
  const button = find();
  act(() => button.focus());
  act(() => rerender());
  expect(find()).toBe(button); // not rebuilt
  expect(document.activeElement).toBe(button);
});

test("a month-only release is listed under its month, not on a day", () => {
  const end = new Date(today.getFullYear(), today.getMonth() + 1, 0);
  const item = {
    normalized_date: `${day.slice(0, 7)}-${end.getDate()}`,
    date_precision: "month" as const,
  };
  renderWithProviders(<Calendar items={[item]} renderEvent={(_, k) => <span key={k}>Someday</span>} />);
  expect(screen.getByRole("heading", { name: formatDate(day.slice(0, 7)) })).toBeTruthy();
  expect(screen.getByText("Someday")).toBeTruthy();
  expect(document.querySelector("button[data-day]:not([disabled])")).toBeNull();
});

test("the agenda groups a month-only release at the end of that month", () => {
  const items = [
    { name: "a", normalized_date: "2027-03-02" },
    { name: "b", normalized_date: "2027-03-31", date_precision: "month" as const },
    { name: "c", normalized_date: "2027-04-20" },
  ];
  const { container } = renderWithProviders(<Agenda items={items} renderItem={(r) => <i key={r.name}>{r.name}</i>} />);
  expect([...container.querySelectorAll("i")].map((e) => e.textContent)).toEqual(["a", "b", "c"]);
  expect(screen.getByRole("heading", { level: 2, name: formatDate("2027-03") })).toBeTruthy();
  expect(screen.queryByRole("heading", { level: 3 })).toBeNull();
});
