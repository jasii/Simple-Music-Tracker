// Who is signed in, in the header; and the banner an install with no login
// shows until its owner sets one up or says that's how they want it.
import { useRef, useState } from "react";
import { Link, useNavigate } from "react-router";
import { LuCircleUser, LuLogOut, LuShieldAlert, LuShieldCheck, LuX } from "react-icons/lu";
import { Button } from "./ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "./ui/dropdown-menu";
import { signOut, useAuth } from "../lib/auth";

/** Whether there is anything to sign out of (not in mode "none"). */
export function useCanSignOut(): boolean {
  const { data } = useAuth();
  return !!data && data.mode !== "none" && data.signed_in;
}

export function AccountMenu() {
  const { data } = useAuth();
  const navigate = useNavigate();
  // Set when the menu went somewhere, so closing it leaves focus on that page.
  const navigated = useRef(false);
  if (!data || data.mode === "none") return null;
  const via = data.method === "oidc" ? (data.oidc.label || "single sign-on") : data.method === "token" ? "access token" : "password";
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" aria-label="Account" className="size-11">
          <LuCircleUser className="size-5" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align="end"
        className="min-w-52"
        onCloseAutoFocus={(e) => {
          if (navigated.current) e.preventDefault();
          navigated.current = false;
        }}
      >
        <DropdownMenuLabel className="font-normal">
          <div className="font-semibold">{data.username ?? "Signed in"}</div>
          <div className="text-xs text-muted-foreground">via {via}</div>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem
          onSelect={() => {
            navigated.current = true;
            navigate("/settings?tab=security");
          }}
        >
          <LuShieldCheck aria-hidden /> Security settings
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => void signOut()}>
          <LuLogOut aria-hidden /> Sign out
        </DropdownMenuItem>
        {data.method === "oidc" && data.oidc.logout_url && (
          <DropdownMenuItem onSelect={() => void signOut(data.oidc.logout_url!)}>
            <LuLogOut aria-hidden /> Sign out of {data.oidc.label.replace(/^Sign in with /, "") || "SSO"} too
          </DropdownMenuItem>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

const DISMISSED = "smtNoLoginBannerDismissed";

function readDismissed(): boolean {
  try {
    return localStorage.getItem(DISMISSED) === "1";
  } catch {
    return false;
  }
}

export function NoLoginBanner() {
  const { data } = useAuth();
  const [dismissed, setDismissed] = useState(readDismissed);
  // Only an install that is open because it predates accounts; one whose
  // owner picked "No login" knows.
  if (!data || data.mode !== "none" || data.mode_chosen || dismissed) return null;
  function dismiss() {
    try {
      localStorage.setItem(DISMISSED, "1");
    } catch {
      // Private window: it just comes back next time.
    }
    setDismissed(true);
  }
  return (
    <div role="status" className="mb-4 flex items-start gap-3 rounded-lg border bg-card px-4 py-3 text-sm">
      <LuShieldAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
      <p className="flex-1">
        This app has no login: anyone who can reach it can use it and change its settings.{" "}
        <Link to="/settings?tab=security" className="font-medium underline underline-offset-4">Set one up</Link>
      </p>
      <button type="button" onClick={dismiss} aria-label="Dismiss" className="-m-1 rounded-sm p-1 text-muted-foreground hover:text-foreground">
        <LuX className="size-4" />
      </button>
    </div>
  );
}
