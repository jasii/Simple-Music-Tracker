// "Past weeks": how far before this week a release list reaches, the same
// control on Discover and Upcoming. 0 is from this week on, N is N weeks
// back, and PAST_ALL is everything the app keeps (Settings > Discovery >
// History).
import { LuHistory } from "react-icons/lu";
import { Button } from "./ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "./ui/dropdown-menu";

export const PAST_ALL = -1;
const CHOICES = [1, 2, 4, 8];

interface PastWeeksProps {
  value: number;
  onChange: (weeks: number) => void;
  /** The most weeks there are to show (what History keeps), when known. */
  max?: number | null;
  /** For the number field's label. */
  id: string;
}

/** The choices on their own, for a menu that holds more than these. */
export function PastWeeksChoices({ value, onChange, max, id }: PastWeeksProps) {
  const cap = max ?? 52;
  return (
    <>
        <DropdownMenuLabel>Show releases from</DropdownMenuLabel>
        <DropdownMenuRadioGroup value={String(value)} onValueChange={(v) => onChange(Number(v))}>
          <DropdownMenuRadioItem value="0">This week on</DropdownMenuRadioItem>
          {CHOICES.filter((n) => n < cap).map((n) => (
            <DropdownMenuRadioItem key={n} value={String(n)}>
              {n} week{n === 1 ? "" : "s"} back
            </DropdownMenuRadioItem>
          ))}
          <DropdownMenuRadioItem value={String(PAST_ALL)}>
            {max ? `All ${max} weeks History keeps` : "Everything History keeps"}
          </DropdownMenuRadioItem>
        </DropdownMenuRadioGroup>
        <DropdownMenuSeparator />
        <div className="flex items-center gap-2 px-2 py-1.5 text-sm">
          <label htmlFor={id} className="text-muted-foreground">Weeks back</label>
          {/* Keys typed here mustn't reach the menu's own type-ahead. */}
          <input
            id={id}
            type="number"
            inputMode="numeric"
            min={0}
            max={cap}
            value={value > 0 ? value : ""}
            placeholder="0"
            onKeyDown={(e) => e.stopPropagation()}
            onChange={(e) => onChange(Math.max(0, Math.min(cap, Math.floor(Number(e.target.value) || 0))))}
            className="h-7 w-14 rounded-md border border-input bg-transparent max-sm:h-8 px-1.5 text-center tabular-nums [appearance:textfield] focus-visible:outline-2 focus-visible:outline-ring [&::-webkit-inner-spin-button]:appearance-none"
          />
        </div>
    </>
  );
}

export function PastWeeks({
  value,
  onChange,
  max,
  id,
}: PastWeeksProps) {
  const label = value === PAST_ALL ? "All past weeks" : value ? `Past ${value} wk` : "Past weeks";
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button size="sm" variant={value ? "secondary" : "outline"} aria-label="Past weeks">
          <LuHistory />
          {/* Icon only on a phone, so the toolbar stays compact. */}
          <span className="hidden sm:inline">{label}</span>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-56">
        <PastWeeksChoices value={value} onChange={onChange} max={max} id={id} />
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
