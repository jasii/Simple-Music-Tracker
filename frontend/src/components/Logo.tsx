// The record mark next to the app's name.
export function Logo({ className = "size-6" }: { className?: string }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className={`${className} text-brand`}>
      <circle cx="12" cy="12" r="10" fill="currentColor" />
      <circle cx="12" cy="12" r="6" fill="none" stroke="var(--background)" strokeWidth="0.75" opacity="0.6" />
      <circle cx="12" cy="12" r="3" fill="var(--background)" />
      <circle cx="12" cy="12" r="0.9" fill="currentColor" />
    </svg>
  );
}
