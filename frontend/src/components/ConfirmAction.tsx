// "Are you sure?" for actions that can't be undone.
import { useRef, useState } from "react";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "./ui/alert-dialog";
import { buttonVariants } from "./ui/button";

export interface Confirmation {
  title: string;
  /** Names the thing and what happens to it. */
  description: string;
  /** The button, named after the action. */
  action: string;
  destructive?: boolean;
  run: () => unknown;
}

/** `confirm(...)` asks, then runs. Render `confirmDialog`. */
export function useConfirm() {
  const [asking, setAsking] = useState<Confirmation | null>(null);
  // There is no trigger element for the dialog to hand focus back to.
  const before = useRef<HTMLElement | null>(null);

  function confirm(next: Confirmation) {
    before.current = document.activeElement as HTMLElement | null;
    setAsking(next);
  }

  const confirmDialog = asking && (
    <AlertDialog open onOpenChange={(open) => { if (!open) setAsking(null); }}>
      <AlertDialogContent
        onCloseAutoFocus={(e) => {
          e.preventDefault();
          before.current?.focus();
        }}
      >
        <AlertDialogHeader>
          <AlertDialogTitle>{asking.title}</AlertDialogTitle>
          <AlertDialogDescription>{asking.description}</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction
            className={asking.destructive ? buttonVariants({ variant: "destructive" }) : undefined}
            onClick={() => void asking.run()}
          >
            {asking.action}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );

  return { confirm, confirmDialog };
}
