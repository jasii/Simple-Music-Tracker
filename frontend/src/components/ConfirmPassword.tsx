// The "type your password again" dialog for actions the server only allows
// shortly after it (403 "confirm_password", app/routes/auth.py).
import { useState } from "react";
import { authCall } from "../lib/auth";
import { Button } from "./ui/button";
import { Dialog, DialogContent, DialogTitle } from "./ui/dialog";
import { Input } from "./ui/input";

interface Waiting {
  action: () => Promise<void>;
  resolve: () => void;
  reject: (err: unknown) => void;
}

function ConfirmPassword({ waiting, onClose }: { waiting: Waiting; onClose: () => void }) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await authCall("/api/auth/confirm", "POST", { password });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
      setBusy(false);
      return;
    }
    onClose();
    waiting.action().then(waiting.resolve, waiting.reject);
  }

  function cancel() {
    onClose();
    waiting.resolve();
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open) cancel(); }}>
      <DialogContent className="w-full max-w-sm p-4" aria-describedby={undefined}>
        <DialogTitle>Enter your password</DialogTitle>
        <form onSubmit={submit} className="mt-3">
          <Input type="password" aria-label="Password" autoComplete="current-password" autoFocus required
            value={password} onChange={(e) => setPassword(e.target.value)} />
          {error && <p role="alert" className="mt-2 text-sm text-destructive">{error}</p>}
          <div className="mt-3 flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={cancel}>Cancel</Button>
            <Button type="submit" disabled={busy}>Confirm</Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/**
 * `guard(action)` runs the action; when the server wants the password first it
 * asks, then runs the action again. Cancelling does nothing. Render `dialog`.
 */
export function useConfirmPassword() {
  const [waiting, setWaiting] = useState<Waiting | null>(null);

  async function guard(action: () => Promise<void>): Promise<void> {
    try {
      await action();
    } catch (err) {
      if (!(err instanceof Error) || err.message !== "confirm_password") throw err;
      await new Promise<void>((resolve, reject) => setWaiting({ action, resolve, reject }));
    }
  }

  return { guard, dialog: waiting && <ConfirmPassword waiting={waiting} onClose={() => setWaiting(null)} /> };
}
