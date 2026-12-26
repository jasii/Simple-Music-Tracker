---
name: Simple Music Tracker
description: Quiet, dense, self-hosted release tracker; neutral shadcn surfaces, pure-black dark mode, one vinyl-blue accent.
colors:
  background-light: "oklch(1 0 0)"
  foreground-light: "oklch(0.145 0 0)"
  muted-foreground-light: "oklch(0.50 0 0)"
  border-light: "oklch(0.922 0 0)"
  input-light: "oklch(0.66 0 0)"
  brand-light: "oklch(0.51 0.14 240)"
  warning-light: "oklch(0.53 0.13 60)"
  success-light: "oklch(0.5 0.12 155)"
  destructive-light: "oklch(0.52 0.21 27.325)"
  background-amoled: "oklch(0 0 0)"
  foreground-amoled: "oklch(0.985 0 0)"
  card-amoled: "oklch(0.16 0 0)"
  popover-amoled: "oklch(0.18 0 0)"
  muted-amoled: "oklch(0.24 0 0)"
  muted-foreground-amoled: "oklch(0.708 0 0)"
  border-amoled: "oklch(1 0 0 / 12%)"
  input-amoled: "oklch(1 0 0 / 38%)"
  brand-amoled: "oklch(0.78 0.11 230)"
  warning-amoled: "oklch(0.8 0.13 70)"
  success-amoled: "oklch(0.78 0.13 155)"
  destructive-amoled: "oklch(0.704 0.191 22.216)"
typography:
  page-title:
    fontFamily: "Schibsted Grotesk Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "1.5rem"
    fontWeight: 700
    letterSpacing: "-0.015em"
  body:
    fontFamily: "system sans"
    fontSize: "0.875rem"
    fontWeight: 400
  label:
    fontFamily: "system sans"
    fontSize: "0.75rem"
    fontWeight: 500
rounded:
  sm: "6px"
  md: "8px"
  lg: "10px"
  xl: "14px"
  full: "9999px"
spacing:
  gap-tight: "4px"
  gap: "8px"
  gap-row: "12px"
  gap-section: "16px"
components:
  button-default:
    backgroundColor: "{colors.foreground-light}"
    textColor: "{colors.background-light}"
    rounded: "{rounded.md}"
    height: "36px"
    padding: "8px 16px"
  button-outline-xs:
    textColor: "{colors.foreground-light}"
    rounded: "{rounded.md}"
    height: "24px"
    padding: "0 8px"
  badge-unseen:
    backgroundColor: "{colors.brand-light}"
    textColor: "{colors.brand-light}"
    rounded: "{rounded.full}"
  card:
    backgroundColor: "{colors.background-light}"
    rounded: "{rounded.xl}"
    padding: "24px 0"
---

# Design System: Simple Music Tracker

## Overview

**Creative North Star: "The Quiet Record Shelf"**

An operate-mode tool: dense, calm, scannable. Neutral greys carry everything; dark mode is true AMOLED black with slightly lifted cards. A single accent, the blue of a vinyl label, marks only the few places that need to say "here" or "new". Tables and rows do the work; chrome stays out of the way.

Pages are one narrow column (max 60rem), a sticky header, a single toolbar row per page, and rows with one primary action plus a "…" overflow menu. On phones the header nav gives way to a bottom tab bar.

**Key Characteristics:**
- Neutral shadcn palette in oklch, zero chroma except brand, warning, success, destructive.
- Pure black canvas in dark; depth by tonal step, not shadow.
- One display voice, only on h1 and the header wordmark.
- Booleans are Switches; state changes are undoable toasts, not confirm dialogs.
- Quiet state, loud call to action: the common state is muted text, the decision is the outlined button.

## Colors

Greyscale plus one blue. Values live in the frontmatter; light and AMOLED are separate sets.

### Primary
- **Vinyl-Label Blue** (`--brand`): logo disc, current nav item underline, active phone tab marker (2px bar), unseen count pill (tinted `--brand-muted`, 12% light / 16% dark; solid `bg-brand` on the tab bar), focus caret, text selection. Never a large fill.

### Secondary
- **Warning Amber** (`--warning`): partial or incomplete counts, text only.
- **Success Green** (`--success`): complete state, text only.
- **Destructive Red** (`--destructive`): destructive actions and invalid fields.

### Neutral
- **Canvas** (`--background`): white / pure black. `html.dark` is also forced to #000 for overscroll.
- **Card / Popover** (`--card`, `--popover`): oklch 0.16 / 0.18 in dark; the only lift.
- **Muted text** (`--muted-foreground`): secondary copy, footer, hints.
- **Hairline** (`--border`): 12% white in dark; dividers, cards, tables and button outlines. Decoration only.
- **Field edge** (`--input`): the outline of inputs, selects, checkboxes, radios and the off switch.

### Named Rules
**The Outline Rule.** An edge you need in order to find a control (`--input`) reaches 3:1 against what is behind it; an edge that only separates (`--border`) does not have to. Never use `--input` for a divider or card.
**The Contrast Rule.** Text reaches 4.5:1 on every surface it sits on, in both themes. Dim with the muted token rather than opacity; on the blue tint of a playing row, give a tinted badge a `bg-background` fill.
**The One Accent Rule.** Brand blue marks identity, location, newness, focus, selection. If it fills an area larger than a pill, it is wrong.
**The Source Colour Exception.** Discover sources keep their own colour on purpose, as a small dot beside muted source text (not a chip); they are identification, not theme. The Metascore stays a Badge.

## Typography

**Display Font:** Schibsted Grotesk Variable (fallback ui-sans-serif, system-ui)
**Body Font:** system sans (platform metrics keep dense tables compact)

**Character:** a single grotesk voice for titles over a neutral system face.

### Hierarchy
- **Page title** (700, 1.5rem / text-2xl, letter-spacing -0.015em, balanced wrap): h1 only.
- **Section title** (text-lg / text-xl): h2/h3 inside pages and settings sections.
- **Body** (400, 0.875rem): the default; tables, rows, forms (text-sm dominates).
- **Label** (500, 0.75rem): badges, xs buttons, metadata (text-xs).
- **Wordmark** (600, 1.05rem, tight tracking): header only.

### Named Rules
**The One Display Voice Rule.** Display face on h1 and the wordmark only; never on rows, buttons, or labels.
**The Tabular Rule.** Tables use tabular-nums so counts and dates align.

## Layout

Single column, `max-w-[60rem]`, `px-4 py-4`, centred; header and footer share the width. Header is sticky with a bottom hairline and honours safe-area insets; header nav links are min 44px tall. A pre-load status button with a popover (PrewarmButton) lives in the header, not in a page banner.

**Phone (<40rem).** Header nav is hidden. A fixed bottom tab bar (MobileTabBar) shows the first 4 visible nav pages in the user's own order plus a "More" menu holding the rest and the colour-mode toggle; the active tab gets a 2px brand marker, Discover carries the unseen badge. `--tabbar-h` (3.5rem + max(0, safe-area-bottom - 1rem); 0 from `sm` up) is the height every other fixed bottom element (preview player, TableActionBar, footer padding) stacks above. While the preview player is docked it publishes its height as `--player-h` (measured, 0 when closed); the footer's bottom padding and TableActionBar add it, so add nothing else for it. The document does not scroll on phones: html/body are overflow hidden and the page scrolls in `#scroll-root` (lib/scrollRoot.ts; scroll memory goes through its helpers) so the browser toolbar stays put and the fixed bar does not jump. Rhythm is gap-2 (8px) inside controls, gap-3 (12px) between row parts, gap-4 (16px) between blocks. Each page has one toolbar row (Discover: Filters and Playback dropdowns; Playback is icon-only on phones). Settings has eight sections: Monitoring (key `library`), Sources, Discovery, Downloads, Notifications, General, Security, System. Card headings are h2, or h3 when nested under a GroupHeading (Nested in settings/shared.tsx).

## Elevation & Depth

Flat and tonal. Dark mode separates by card/popover lightness and 12% white hairlines. Shadows are `shadow-xs`/`shadow-sm` at most (outline buttons, Card); floating `components/ui` menus and dialogs are the exception. Floating app surfaces (the selection bar, the pre-load popover) are a border and the `popover` background.

**Motion.** `prefers-reduced-motion` turns off CSS animation, transitions and smooth scrolling in global.css. A scroll started from script takes its behaviour from `scrollBehavior()` (lib/scrollRoot.ts).

## Shapes

Base radius 0.625rem (10px); scale sm 6, md 8, lg 10, xl 14. Buttons and inputs md, cards xl, badges and the unseen count fully round. Borders are 1px hairlines; focus is a 3px ring at 50% `--ring` (blue-tinted).

## Components

### Buttons
- **Shape:** md radius (8px); default 36px high, sm 32, xs 24 (with an enlarged 32px hit area), icon sizes match.
- **Primary:** inverted neutral (`--primary`), not brand.
- **Outline:** bordered, hover to `--accent`; the standard row action.
- **Ghost / secondary / link / destructive** as shadcn.
- **Newness** is always `brand` (badge, unseen count), never `primary`.
- **Canonical Follow/Notify control (FollowControl, the only one):** outline xs "+ Follow" is the call to action; "✓ Following" is ghost, muted text; a labelled Notify/Notifying toggle (bell, `aria-pressed`) appears only while following. Grows to h-9 on `pointer-coarse`.

### Rows and menus
**Phone rows.** Below `sm` a table row folds its count columns into a muted line under the name, and artwork shrinks (72px on Upcoming, 48px on the artist page) so the title keeps at least 180px at 390px wide.
One primary action per row; everything else under a "…" overflow DropdownMenu (Ignore on Artists and Discover; service links under an "Open on" label on Discover). Secondary row text stays muted: source text with colour dot, a quiet "Heard" check button, at most 3 genre tags then a "+N" control.

### Lists
**Progressive lists.** Long lists draw in batches: Discover draws 30 rows (`PAGE_ROWS`), then more as a sentinel nears view (`useDrawnRows`); a new filter or sort resets it. Artists keeps secondary tools out of sight: duplicates open from a stats-line link, add-by-ID sits behind "+ Add artist", background progress is one muted line with a spinner, not an Alert.

### Inputs / Fields
Switch for every boolean (Toggle helper); Checkbox only for multi-select. Focus: 3px ring. Invalid: destructive border and ring. Secondary explanations sit in LearnMore collapsibles.

### Navigation
Desktop: text links, muted by default, foreground plus 2px brand underline when current, underline on hover. Unseen pill on Discover (99+ cap). Colour-mode button at the end. Phone: see Layout.

### Page states
`PageState` (components/PageState.tsx) wraps anything that loads: loading, an error with "Try again", then the empty message. Never show an empty message for a failed load. A record that does not exist uses `NotFound` with a heading and a link back.

### Feedback
Sonner toasts with Undo for reversible actions (e.g. ignoring an artist). Tooltips stay closed on `(hover: none)` devices, so nothing may live only in a tooltip. Release art without an image uses the muted `.vinyl-art` placeholder.

## Do's and Don'ts

### Do:
- **Do** use semantic tokens (`bg-background`, `text-muted-foreground`, `text-brand`), never raw colours, except source dots.
- **Do** keep pointer cursor on anything clickable (global.css rule) and not-allowed on disabled.
- **Do** make the common state quiet and the decision loud (muted "Following", outlined "Follow").
- **Do** offset new fixed bottom UI by `--tabbar-h`.
- **Do** give every new boolean a Switch and every reversible action an undo toast.

### Don't:
- **Don't** use brand blue for large fills or body text.
- **Don't** use the display face outside h1 and the wordmark.
- **Don't** put more than one primary action on a row; overflow the rest.
- **Don't** add shadows beyond shadow-xs / shadow-sm, or lift dark surfaces with colour instead of the card step.
- **Don't** rely on tooltips or hover for information a touch user needs.
- **Don't** render a long list in full; draw it progressively.
