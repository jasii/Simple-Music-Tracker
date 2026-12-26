// Floating selection bar for tables, driven by TanStack row-selection state
// (the page passes the selected count + a clear handler).
import type { ReactNode } from "react";
import { createPortal } from "react-dom";
import { LuX } from "react-icons/lu";
import { Button } from "./ui/button";
import { Separator } from "./ui/separator";
import { Tooltip, TooltipContent, TooltipTrigger } from "./ui/tooltip";

export function TableActionBar({
  open,
  count,
  onClear,
  label = "selected",
  children,
}: {
  open: boolean;
  count: number;
  onClear: () => void;
  label?: string;
  children: ReactNode;
}) {
  if (!open) return null;
  return createPortal(
    // Centred with margins: from left-1/2 it could only be half the screen wide,
    // which stacked the buttons on a phone.
    <div
      role="region"
      aria-label="Selection actions"
      className="fixed inset-x-4 bottom-[calc(1.5rem+env(safe-area-inset-bottom)+var(--player-h,0px)+var(--tabbar-h,0px))] z-50 mx-auto w-fit rounded-lg border bg-popover px-3 py-2 shadow-lg">
      <div className="flex flex-wrap items-center gap-3">
        <span className="font-medium whitespace-nowrap">{count} {label}</span>
        <Separator orientation="vertical" className="h-5" />
        {children}
        <Tooltip>
          <TooltipTrigger asChild>
            <Button variant="ghost" size="icon-sm" aria-label="Clear selection" onClick={onClear}>
              <LuX />
            </Button>
          </TooltipTrigger>
          <TooltipContent>Clear selection</TooltipContent>
        </Tooltip>
      </div>
    </div>,
    document.body,
  );
}
