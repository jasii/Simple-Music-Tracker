import { toast } from "sonner";

/** Why something failed, in words fit to show. */
export function reason(err: unknown): string {
  return err instanceof Error && err.message ? err.message : "Something went wrong.";
}

/** Says what didn't happen and why. */
export function toastError(err: unknown, action: string) {
  toast.error(action, { description: reason(err) });
}
