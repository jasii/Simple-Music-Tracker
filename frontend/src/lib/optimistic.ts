import { toastError } from "./toastError";

/**
 * Shows a change before the server has confirmed it. `apply` makes the change
 * and returns the function that puts the previous value back; that runs, and
 * the user is told, if the request fails. Resolves to whether it worked.
 */
export async function optimistic({ apply, request, error }: {
  apply: () => () => void;
  request: () => Promise<unknown>;
  error: string;
}): Promise<boolean> {
  const restore = apply();
  try {
    await request();
    return true;
  } catch (err) {
    restore();
    toastError(err, error);
    return false;
  }
}
