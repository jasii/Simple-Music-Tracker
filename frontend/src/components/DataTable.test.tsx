import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { createColumnHelper, type RowSelectionState } from "@tanstack/react-table";
import { expect, test } from "vitest";
import { renderWithProviders } from "../test/render";
import { BoxCheck } from "./BoxCheck";
import { DataTable } from "./DataTable";

const col = createColumnHelper<{ name: string }>();
const data = [{ name: "Alpha" }];

function Table() {
  const [selection, setSelection] = useState<RowSelectionState>({});
  // Built on every render, as the pages do.
  const columns = [
    col.display({
      id: "select",
      cell: ({ row }) => (
        <BoxCheck checked={row.getIsSelected()} onChange={(v) => row.toggleSelected(v)} label={`Select ${row.original.name}`} />
      ),
    }),
  ];
  return (
    <DataTable data={data} columns={columns} enableRowSelection rowSelection={selection} onRowSelectionChange={setSelection} />
  );
}

test("a row checkbox keeps keyboard focus when toggled", async () => {
  renderWithProviders(<Table />);
  const box = screen.getByRole("checkbox", { name: "Select Alpha" });
  box.focus();
  await userEvent.keyboard(" ");
  expect(screen.getByRole("checkbox", { name: "Select Alpha" }).getAttribute("aria-checked")).toBe("true");
  expect(document.activeElement).toBe(box);
});
