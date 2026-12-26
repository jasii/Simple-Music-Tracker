import { Checkbox } from "./ui/checkbox";

// A compact, accessible checkbox. Shared by the Artists table and the
// discography table.
export function BoxCheck({
  checked,
  onChange,
  label,
  disabled,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: string;
  disabled?: boolean;
}) {
  return (
    // The box stays small; the label around it is what a finger or cursor hits.
    <label className="inline-flex size-6 cursor-pointer items-center justify-center align-middle max-md:size-8 pointer-coarse:size-8">
      <Checkbox
        checked={checked}
        disabled={disabled}
        aria-label={label}
        onCheckedChange={(v) => onChange(v === true)}
      />
    </label>
  );
}
