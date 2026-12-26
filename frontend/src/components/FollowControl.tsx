// Follow, and Notify once followed: one control for every list that offers it
// (Discover, Artists, Following, the similar-artist cards), so the same state
// looks the same everywhere.
//
// The emphasis runs the way the decision does. "Follow" is the call to action,
// so it's the outlined button; "Following" is just the state most rows are in
// (thousands of them on Artists), so it's quiet text with a check, there to
// be clicked when you want out. Notify only exists for an artist you follow.
import { LuBell, LuBellRing, LuCheck, LuPlus } from "react-icons/lu";
import { Button } from "./ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "./ui/tooltip";
import { cn } from "../lib/utils";

// Taller on touch screens, where 24px is too small a target.
const TOUCH = "pointer-coarse:h-9 pointer-coarse:px-3";

export function FollowControl({
  name,
  following,
  notifying,
  busy,
  notifyBusy,
  onToggleFollow,
  onToggleNotify,
  compact,
  className,
}: {
  /** Artist name, for the buttons' labels. */
  name: string;
  following: boolean;
  /** Leave undefined where notifications don't apply: no Notify button. */
  notifying?: boolean;
  busy?: boolean;
  notifyBusy?: boolean;
  onToggleFollow: () => void;
  onToggleNotify?: () => void;
  /** Icons only below md (labels kept for screen readers): for a table
      column that has to fit beside a name on a phone. */
  compact?: boolean;
  className?: string;
}) {
  const label = (text: string) => <span className={compact ? "max-md:sr-only" : undefined}>{text}</span>;
  return (
    <div className={cn("flex flex-wrap items-center gap-1", className)}>
      {following ? (
        <Button
          size="xs"
          variant="ghost"
          className={cn("text-muted-foreground hover:text-foreground", TOUCH)}
          disabled={busy}
          aria-label={`Unfollow ${name}`}
          title={`Following ${name}. Click to unfollow.`}
          onClick={onToggleFollow}
        >
          <LuCheck aria-hidden />
          {label("Following")}
        </Button>
      ) : (
        <Button
          size="xs"
          variant="outline"
          className={TOUCH}
          disabled={busy}
          aria-label={`Follow ${name}`}
          onClick={onToggleFollow}
        >
          <LuPlus aria-hidden />
          Follow
        </Button>
      )}
      {following && notifying !== undefined && onToggleNotify && (
        <Tooltip>
          <TooltipTrigger asChild>
            {/* Labelled rather than a bare bell: an icon alone said nothing
                about which state it was in. */}
            <Button
              size="xs"
              variant="ghost"
              className={cn(notifying ? "text-foreground" : "text-muted-foreground hover:text-foreground", TOUCH)}
              disabled={notifyBusy}
              aria-pressed={notifying}
              aria-label={notifying ? `Stop notifying for ${name}` : `Notify for ${name}`}
              onClick={onToggleNotify}
            >
              {notifying ? <LuBellRing aria-hidden /> : <LuBell aria-hidden />}
              {label(notifying ? "Notifying" : "Notify")}
            </Button>
          </TooltipTrigger>
          <TooltipContent>
            {notifying
              ? `You'll be notified when ${name} releases something. Click to stop.`
              : `Get notified when ${name} releases something.`}
          </TooltipContent>
        </Tooltip>
      )}
    </div>
  );
}
