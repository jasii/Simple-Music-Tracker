// Headless table built on TanStack Table (@tanstack/react-table), rendered
// through the shadcn Table primitives. Pagination, sorting and row-selection
// state are owned by the library; the pager below is driven entirely by the
// TanStack table API (firstPage/previousPage/nextPage/lastPage + getCanPreviousPage etc.).
import { useEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import {
  LuChevronDown,
  LuChevronLeft,
  LuChevronRight,
  LuChevronUp,
  LuChevronsLeft,
  LuChevronsRight,
} from "react-icons/lu";
import {
  getCoreRowModel,
  getPaginationRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type OnChangeFn,
  type PaginationState,
  type RowData,
  type RowSelectionState,
  type SortingState,
} from "@tanstack/react-table";
import { Button } from "./ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "./ui/table";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./ui/select";

// Per-column layout hints, read off columnDef.meta in the renderer.
declare module "@tanstack/react-table" {
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  interface ColumnMeta<TData extends RowData, TValue> {
    width?: string;
    align?: "start" | "center" | "end";
    /** Hidden below md: the row shows it some other way on a phone. */
    phoneHidden?: boolean;
    /** Classes for the column's cells. */
    cellClass?: string;
    /** A control beside the header, outside its sort button. */
    help?: ReactNode;
  }
}

// Keep the first column pinned while the table scrolls sideways on small
// screens; from md up the table fits, so it is a plain cell.
const stickyFirst = "max-md:sticky max-md:left-0 max-md:z-10 max-md:bg-background";

const alignCls = (a?: "start" | "center" | "end") =>
  a === "center" ? "text-center" : a === "end" ? "text-right" : "";
const phoneCls = (hidden?: boolean) => (hidden ? " max-md:hidden" : "");

// Calls a column's cell or header as a function, not as a component the way
// flexRender does: callers build their columns on every render, and a new
// component type would remount the cell, dropping keyboard focus. So cells
// must not use hooks.
function render<C extends object>(def: ReactNode | ((context: C) => unknown), context: C): ReactNode {
  return typeof def === "function" ? (def(context) as ReactNode) : def;
}

export interface PageSizeOption {
  label: string;
  value: string; // "all" expands to the full row count
}

export interface DataTableProps<T> {
  data: T[];
  columns: ColumnDef<T, any>[];
  getRowId?: (row: T) => string;
  enableRowSelection?: boolean;
  rowSelection?: RowSelectionState;
  onRowSelectionChange?: OnChangeFn<RowSelectionState>;
  // Sorting
  initialSorting?: SortingState;
  // Pagination
  initialPageSize?: number;
  pageSizeOptions?: PageSizeOption[]; // renders a page-size <Select> when set
  summary?: (shown: number, total: number) => string;
  // States
  loading?: boolean;
  loadingText?: string;
  emptyText?: string;
  // Image URL per row (e.g. album art). When set, the next page's images are
  // prefetched into the browser cache so paging forward paints instantly --
  // unrendered rows otherwise only start downloading art once switched to.
  prefetchUrl?: (row: T) => string | null | undefined;
  // Paged on the server: *data* is one page, and the page, page size and
  // column sort live with the caller, which fetches the page they describe.
  server?: ServerPaging;
  /** Narrower cell padding below md, for a table that has to fit a phone. */
  compactPhone?: boolean;
}

export interface ServerPaging {
  /** Every row matching the filters, across all pages. */
  total: number;
  pageIndex: number;
  onPageIndexChange: (index: number) => void;
  /** A number, or "all". */
  pageSize: string;
  onPageSizeChange: (value: string) => void;
  sorting: SortingState;
  onSortingChange: OnChangeFn<SortingState>;
}

export function DataTable<T>({
  data,
  columns,
  getRowId,
  enableRowSelection,
  rowSelection,
  onRowSelectionChange,
  initialSorting = [],
  initialPageSize = 50,
  pageSizeOptions,
  summary,
  loading,
  loadingText = "Loading...",
  emptyText = "Nothing to show.",
  prefetchUrl,
  server,
  compactPhone,
}: DataTableProps<T>) {
  const [localSorting, setSorting] = useState<SortingState>(initialSorting);
  const [localPagination, setPagination] = useState<PaginationState>({ pageIndex: 0, pageSize: initialPageSize });
  const [localPageSizeChoice, setPageSizeChoice] = useState(String(initialPageSize));
  const serverSize = server ? (server.pageSize === "all" ? server.total || 1 : Number(server.pageSize)) : 0;
  const sorting = server ? server.sorting : localSorting;
  const pagination = server ? { pageIndex: server.pageIndex, pageSize: serverSize } : localPagination;
  const pageSizeChoice = server ? server.pageSize : localPageSizeChoice;

  const table = useReactTable({
    data,
    columns,
    state: {
      sorting,
      pagination,
      ...(rowSelection ? { rowSelection } : {}),
    },
    getRowId,
    enableRowSelection,
    onRowSelectionChange,
    onSortingChange: server ? server.onSortingChange : setSorting,
    onPaginationChange: server
      ? (updater) => {
          const next = typeof updater === "function" ? updater(pagination) : updater;
          server.onPageIndexChange(next.pageIndex);
        }
      : setPagination,
    ...(server
      ? {
          manualPagination: true,
          manualSorting: true,
          pageCount: Math.max(1, Math.ceil(server.total / serverSize)),
        }
      : {}),
    // Don't snap back to page 1 on optimistic row edits; we clamp manually below.
    autoResetPageIndex: false,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getPaginationRowModel: getPaginationRowModel(),
  });

  const pageCount = table.getPageCount();
  const pageIndex = table.getState().pagination.pageIndex;
  // Keep the current page in range as the data set shrinks (search/filter).
  // (The server clamps its own pages.)
  useEffect(() => {
    if (server) return;
    if (pageIndex > pageCount - 1) table.setPageIndex(Math.max(0, pageCount - 1));
  }, [server, pageCount, pageIndex, table]);
  // Keep "All" tracking the live row count as data changes.
  useEffect(() => {
    if (!server && pageSizeChoice === "all") table.setPageSize(data.length || 1);
  }, [server, data.length, pageSizeChoice, table]);

  // Warm the browser cache for the next page's images. Sorted rows (not the
  // paginated model) hold the full filtered set, so slicing one page ahead
  // matches exactly what nextPage() will render.
  useEffect(() => {
    if (!prefetchUrl || server) return;
    const { pageSize } = table.getState().pagination;
    const start = (pageIndex + 1) * pageSize;
    for (const row of table.getSortedRowModel().rows.slice(start, start + pageSize)) {
      const url = prefetchUrl(row.original);
      if (url) new Image().src = url;
    }
  }, [prefetchUrl, server, pageIndex, pagination.pageSize, data, sorting, table]);

  function changePageSize(value: string) {
    if (server) {
      server.onPageSizeChange(value);
      return;
    }
    setPageSizeChoice(value);
    table.setPageSize(value === "all" ? data.length || 1 : Number(value));
    table.setPageIndex(0);
  }

  const tableBox = useRef<HTMLDivElement>(null);
  const overflows = useOverflows(tableBox);
  const pad = compactPhone ? " max-md:px-1" : "";

  const colCount = table.getVisibleFlatColumns().length;
  const rows = table.getRowModel().rows;

  return (
    <>
      {/* isolate: the sticky first column must stay under the app's header. */}
      <div ref={tableBox} className="isolate">
      <Table>
        <TableHeader>
          {table.getHeaderGroups().map((hg) => (
            <TableRow key={hg.id}>
              {hg.headers.map((header, hi) => {
                const meta = header.column.columnDef.meta;
                const canSort = header.column.getCanSort();
                const sortDir = header.column.getIsSorted();
                const content = header.isPlaceholder
                  ? null
                  : render(header.column.columnDef.header, header.getContext());
                const inner = (
                  <>
                    {content}
                    {sortDir === "asc" && <LuChevronUp aria-hidden="true" />}
                    {sortDir === "desc" && <LuChevronDown aria-hidden="true" />}
                  </>
                );
                const innerCls =
                  "inline-flex items-center gap-1 " + (meta?.align === "end" ? "justify-end" : "");
                return (
                  <TableHead
                    key={header.id}
                    style={meta?.width ? { width: meta.width } : undefined}
                    className={(hi === 0 ? stickyFirst + " " : "") + alignCls(meta?.align) + phoneCls(meta?.phoneHidden) + pad}
                    aria-sort={
                      canSort
                        ? sortDir === "asc"
                          ? "ascending"
                          : sortDir === "desc"
                            ? "descending"
                            : "none"
                        : undefined
                    }
                  >
                    {canSort ? (
                      <button
                        type="button"
                        onClick={header.column.getToggleSortingHandler()}
                        className={
                          innerCls +
                          " min-h-6 cursor-pointer select-none rounded-sm font-[inherit] outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 focus-visible:ring-offset-background"
                        }
                      >
                        {inner}
                      </button>
                    ) : (
                      <span className={innerCls}>{inner}</span>
                    )}
                    {meta?.help}
                  </TableHead>
                );
              })}
            </TableRow>
          ))}
        </TableHeader>
        <TableBody>
          {loading ? (
            <TableRow>
              <TableCell colSpan={colCount} className="text-muted-foreground">{loadingText}</TableCell>
            </TableRow>
          ) : rows.length === 0 ? (
            <TableRow>
              <TableCell colSpan={colCount} className="text-muted-foreground">{emptyText}</TableCell>
            </TableRow>
          ) : (
            rows.map((row) => (
              <TableRow key={row.id}>
                {row.getVisibleCells().map((cell, ci) => {
                  const meta = cell.column.columnDef.meta;
                  return (
                    <TableCell key={cell.id} className={(ci === 0 ? stickyFirst + " " : "") + alignCls(meta?.align) + phoneCls(meta?.phoneHidden) + pad + " " + (meta?.cellClass ?? "")}>
                      {render(cell.column.columnDef.cell, cell.getContext())}
                    </TableCell>
                  );
                })}
              </TableRow>
            ))
          )}
        </TableBody>
      </Table>
      </div>
      {overflows && !loading && (
        <p className="mt-1 text-xs text-muted-foreground md:hidden">Swipe sideways to see more columns.</p>
      )}

      {(summary || pageSizeOptions || pageCount > 1) && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {summary && <span className="text-muted-foreground">{summary(rows.length, server ? server.total : data.length)}</span>}
          {pageSizeOptions && (
            <Select value={pageSizeChoice} onValueChange={changePageSize}>
              <SelectTrigger size="sm" className="w-36" aria-label="Rows per page">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {pageSizeOptions.map((item) => (
                  <SelectItem key={item.value} value={item.value}>
                    {item.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}
          <div className="flex-1" />
          {pageCount > 1 && (
            <div className="flex items-center gap-1">
              <Button
                aria-label="First page"
                size="icon-sm"
                variant="ghost"
                disabled={!table.getCanPreviousPage()}
                onClick={() => table.firstPage()}
              >
                <LuChevronsLeft />
              </Button>
              <Button
                aria-label="Previous page"
                size="icon-sm"
                variant="ghost"
                disabled={!table.getCanPreviousPage()}
                onClick={() => table.previousPage()}
              >
                <LuChevronLeft />
              </Button>
              <span className="px-1 text-sm whitespace-nowrap text-muted-foreground">
                Page {pageIndex + 1} of {pageCount}
              </span>
              <Button
                aria-label="Next page"
                size="icon-sm"
                variant="ghost"
                disabled={!table.getCanNextPage()}
                onClick={() => table.nextPage()}
              >
                <LuChevronRight />
              </Button>
              <Button
                aria-label="Last page"
                size="icon-sm"
                variant="ghost"
                disabled={!table.getCanNextPage()}
                onClick={() => table.lastPage()}
              >
                <LuChevronsRight />
              </Button>
            </div>
          )}
        </div>
      )}
    </>
  );
}

// Whether the table is wider than the box it scrolls in.
function useOverflows(box: RefObject<HTMLDivElement | null>): boolean {
  const [overflows, setOverflows] = useState(false);
  useEffect(() => {
    const scroller = box.current?.firstElementChild;
    const table = scroller?.firstElementChild;
    if (!scroller || !table || typeof ResizeObserver === "undefined") return;
    const measure = () => setOverflows(scroller.scrollWidth > scroller.clientWidth + 1);
    const observer = new ResizeObserver(measure);
    observer.observe(scroller);
    observer.observe(table);
    measure();
    return () => observer.disconnect();
  }, [box]);
  return overflows;
}
