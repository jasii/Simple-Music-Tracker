# Audit phase 3: usability and appearance

Task id: 2026-12-23-audit-3-frontend · Started: 2026-12-23 · Host: Joseph's Mac mini · Status: shipped

## Goal

Third of three tasks from the 2026-12-23 audit (background in `2026-12-23-audit-1-stop-damage`). The interface looks coherent, but it hides failures, shows wrong "nothing here" messages, is cramped on phones, and has gaps for keyboard and screen-reader users. This task fixes that **within the existing design**. It is refinement, not a redesign: keep the look, the wording and the behaviour that no step mentions. Start after phase 1. Phase 2 is not required, but where its API fields exist (`date_precision`, `rebuilding`, `total`/`filtered`, Wanted failure reason), use them.

UI audit score today: 12 of 20 (accessibility 2, performance 3, theming 3, responsive 2, implementation integrity 2, each out of 4). Target after this task: 17 or more.

## Acceptance criteria

- [x] With the server answering 500 to every write, each button that changes something shows an error, and the screen returns to the state the server has.
- [x] `/artist/99999999` shows "Artist not found" with a heading and a link back, not an endless "Loading...".
- [x] With the API down, Artists, Following, Upcoming, Missing, Discover, Wanted and Ignored each show an error with a "Try again" button that works, never an "empty" message.
- [x] Settings fields cannot be edited before they load; a change made just before closing the tab is saved; a failed save retries by itself and is announced.
- [x] At 390 px wide no page scrolls sideways, and every Upcoming row gives its title at least 180 px.
- [x] At 390 px wide the phone tab bar never changes order after it first appears.
- [x] Every input, select, icon button and link has an accessible name, and each page has one `h1` with no skipped heading level.
- [x] A "Skip to content" link is the first Tab stop on every page. (Changed during QA: `/login` and the first `/setup` step put the cursor in their first field instead; there is nothing to skip there.)
- [x] Every control has a hit area of at least 24 by 24 px on desktop and 32 px high on phones.
- [x] Browser tab titles name the page, for example "Discover · Simple Music Tracker".
- [x] Copy buttons work over plain HTTP on a LAN address, or show the text selected for manual copying.
- [x] The player skips a track that will not play and says so; single-key shortcuts can be turned off.
- [x] Input outlines reach 3:1 against the background, and all text reaches 4.5:1, in both themes.
- [x] No console errors on any page at 1280 and 390 px, light and dark.
- [x] `npx tsc -b`, `npm run lint`, `npm test`, `npx vite build` and the backend tests pass. `impeccable detect frontend/src` reports nothing.
- [x] A release dated `2027-03` or `2027` is shown as "March 2027" or "2027" everywhere: artist, album, Wanted, Following, Upcoming and Discover.

## Steps

| id | step | files/areas | depends on | status | branch |
|----|------|-------------|------------|--------|--------|
| f1 | API errors, copy helper, test setup | `api.ts`, `lib/apiError.ts`, `lib/copy.ts` (new), `package.json`, `vite.config.ts` | - | merged | audit3-f1 |
| f2 | Page states, titles, skip link, navigation | `components/PageState.tsx` (new), `lib/usePageTitle.ts` (new), `Layout.tsx`, `nav.tsx`, `App.tsx`, `Ignored.tsx` | f1 | merged | audit3-f2 |
| f3 | Settings form that cannot lose edits | `settings/useSettingsForm.ts`, `Settings.tsx`, `settings/shared.tsx`, `setup/steps.tsx` | f1 | merged | audit3-f3 |
| f4 | Artists page | `Artists.tsx`, `DataTable.tsx`, `TableActionBar.tsx`, `BoxCheck.tsx`, `MergeSelected.tsx` | f2 | merged | audit3-f4 |
| f5 | Artist page | `ArtistDetail.tsx`, `ArtistArtwork.tsx`, `app/routes/discography.py` | f4 | merged | audit3-f5 |
| f6 | Album and Following pages | `AlbumDetail.tsx`, `Following.tsx`, `AlbumLinks.tsx` | f2 | merged | audit3-f6 |
| f7 | Upcoming and calendar | `Upcoming.tsx`, `RelView.tsx`, `lib/upcoming.ts` | f2 | merged | audit3-f7 |
| f8 | Missing, Wanted, downloads, artwork review | `Missing.tsx`, `WantedList.tsx`, `Wanted.tsx`, `DownloadsPanel.tsx`, `ArtworkReview.tsx` | f2 | merged | audit3-f8 |
| f9 | Discover | `pages/discover/*` | f2, f7 | merged | audit3-f9 |
| f10 | Player | `PreviewPlayer.tsx`, `lib/playPrefs.ts` | f1 | merged | audit3-f10 |
| f11 | Login, setup and settings sections | `Login.tsx`, `Setup.tsx`, `settings/{SecuritySection,SystemSection,NotificationsSection,LibrarySources,LibrarySection,SsoCard,About}.tsx` | f3 | merged | audit3-f11 |
| f12 | Tokens, surfaces and motion | `shadcn.css`, `global.css`, `color-mode.tsx`, `index.html`, `DESIGN.md` | f5, f6, f8, f9, f10, f11 | merged | audit3-f12 |
| f13 | Whole-app check at both sizes and themes | any frontend file, small fixes only | f12 | merged | audit3-f13 |

## Rules for every builder

Read this section and `DESIGN.md`, then only your own step below.

- **Never use or modify `data/` in the main checkout.** Run the app on a temporary database: from the worktree root, after `npx vite build` in `frontend/`:
  `SMT_DB_PATH=<temp dir>/t.db SMT_NO_BACKGROUND=1 SMT_AUTH_MODE=none uv run --python 3.11 --with-requirements requirements-dev.txt --with gunicorn gunicorn --workers 1 --threads 16 -b 127.0.0.1:<free port> app.main:app`. Add a few artists and releases with a small script that uses `app.db`. Stop the server when done.
- Checks, from `frontend/` (run `npm ci` once): `npx tsc -b`, `npm run lint`, `npm test`, `npx vite build`.
- Paths are under `frontend/src/` unless shown otherwise (`components/`, `pages/`, `lib/`). Line numbers refer to commit `cd634e2`; find functions by name.
- Design rules that are easy to break:
  - Brand blue marks only identity, current location, newness, focus and selection. It is never a large fill or a normal button.
  - One filled (primary) button per page or dialog. Row actions use `variant="outline"`; everything after the first goes in the "…" menu.
  - Semantic colour tokens only. No hex values or palette classes. No shadow above `shadow-sm` on app surfaces; floating `components/ui` menus and dialogs are the exception.
  - Actions that can be undone happen at once and show a toast with "Undo". Only irreversible actions get a dialog (`AlertDialog`, never `window.confirm`).
  - Booleans are `Switch`; `Checkbox` is only for selecting several things.
  - `FollowControl` is the only Follow/Notify control.
  - Nothing important may exist only on hover or in a `title` attribute.
  - Fixed bottom elements sit above `--tabbar-h`. On phones the page scrolls inside `#scroll-root`.
  - Numbers in tables use `tabular-nums`; counts use thousands separators (`toLocaleString`).
- `components/ui/**` is vendored. Change it only where a step says so.
- Add no dependencies except those f1 names.
- For behaviour (errors, undo, polling), write a failing test first. For layout, check at 1280 and 390 px in both themes and report what you saw.
- One conventional commit per step. Do not push or merge.

## Step details

### f1. API errors, copy helper, test setup

**Problems**: `postJSON` and `delJSON` (and `markHeard`, `wishlistRemove`) in `api.ts` never look at `res.ok`, so a failed write looks like a success. Some callers check `r.error`; most do not. `navigator.clipboard` does not exist on plain-HTTP LAN addresses, so copying a calendar link throws and copying a token does nothing at all, without a message.

**Do**
1. `lib/apiError.ts`: `class ApiError extends Error { status; body }`. `getJSON`, `postJSON`, `delJSON` and every raw `fetch` in `api.ts` throw it when `!res.ok`, with the server's `error` text or a plain fallback ("The server could not do that (500)."). A network failure becomes "Can't reach the server." Read the body safely when it is not JSON. Phase 1 made API errors JSON.
2. Some endpoints answer 200 with an `error` field, others answer 4xx with useful content (the 409 scan answer carries the queue state, and phase 2's `confirm_password` is a 403). Go through every caller of a write in `src/`. Known readers of `r.error`: `PreviewPlayer, MergeSelected, DownloadsPanel, WantedList, ArtistDetail, Upcoming, AlbumDetail, Missing, Artists, SystemSection, LibrarySources, SsoCard, discover/index, SimilarArtists, LastfmTab, setup/steps`. Keep each one working: a caller must never lose a message it shows today. Keep edits in those files minimal, since later steps rework them.
3. `lib/toastError.ts`: `toastError(err, "Couldn't follow this artist")` shows the action and the reason. Add `lib/optimistic.ts`: a helper that applies a change, runs the request, and on failure restores the previous value and calls `toastError`.
4. `lib/copy.ts`: `copyText(text): Promise<boolean>`. Use the clipboard API when it exists and `isSecureContext`; otherwise a hidden textarea with `execCommand("copy")`. Callers toast "Copied", or on failure select the visible text and say "Press Ctrl+C to copy" (Cmd on a Mac). Use it in `SecuritySection.tsx:294`, `SystemSection.tsx:122` and `SsoCard.tsx:51`.
5. Test setup: add dev dependencies `@testing-library/react`, `@testing-library/user-event`, `jsdom`. Configure vitest for `*.test.tsx`, plus a `test/render.tsx` helper with the query client, router and nav providers.

**Tests**: 500 with JSON, 500 with HTML, 409 with a body, network failure; `copyText` with and without `navigator.clipboard`; `optimistic` rolls back.

### f2. Page states, titles, skip link, navigation

**Problems**: confirmed on screen: a missing artist shows "Loading..." for ever with no heading. Pages show an empty state when the request failed. `document.title` is the same everywhere. There is no skip link, and the header `<nav>` has no label. The phone tab bar first shows a built-in order (`nav.tsx` `FALLBACK`), then reorders when `/api/nav` answers, so people tap the wrong page. Unknown addresses redirect without a word.

**Do**
1. `components/PageState.tsx`: `<PageState query={q} empty={...} skeleton={...}>`. It shows a skeleton while there is no data (after 150 ms, to avoid flicker), an error with the reason and "Try again" (`q.refetch()`), a not-found variant for 404 with a link back, and the empty state only after a successful answer. If data exists but a refresh failed, keep the data and show a small "Couldn't refresh. Try again" line. Errors use `role="alert"`, loading uses `aria-busy`.
2. `lib/usePageTitle.ts`, used on every page: "Upcoming · Simple Music Tracker", or the artist or album name.
3. `Layout.tsx`: a "Skip to content" link as the first focusable element, visible on focus, that focuses `<main id="content" tabIndex={-1}>`. Label both navs "Main". After a route change, move focus to `<main>` without scrolling, except on back and forward, where `ScrollMemory` restores the position. Remove the JSON API link from the footer.
4. `nav.tsx`: keep the last answer in `localStorage` (guarded with try/catch) and start from it. With nothing stored, show tab-shaped skeletons instead of `FALLBACK`. Use `FALLBACK` only when the request fails.
5. `App.tsx`: `*` shows a "Page not found" page inside the layout, with a link home.
6. Use `PageState` on Ignored as the first page. Steps f4 to f9 do the others.

**Tests**: each `PageState` branch; nav starts from the stored order; the skip link moves focus; an unknown address shows the not-found page.

### f3. Settings form that cannot lose edits

**Problems** (`useSettingsForm.ts`): the form is editable while still blank before the load finishes, and has no error handling for that load. Closing the tab inside the 700 ms delay loses the last change. "Save failed - will retry" only retries when something else is edited. `flush()` resolves even after a failure, so the setup wizard moves on. The status is not announced. Half-typed addresses are saved.

**Do**
1. Return `status: "loading" | "ready" | "error"`. Show skeleton rows while loading and `PageState`'s error with a retry. Nothing is editable before `ready`.
2. On `pagehide` and when `visibilityState` becomes `hidden`, send pending values with `fetch(..., {keepalive: true})`.
3. After a failure retry after 2, 5, 15 and then every 30 seconds, and at once on the `online` event. Newer values for the same key win. One save at a time.
4. `flush()` rejects on failure. The setup wizard stays on the step and shows the error.
5. Put the status in one `role="status"` element: "Saving…", "Saved", "Couldn't save. Trying again…", fixed in place so the page does not jump.
6. `set(key, value, {commit: "blur"})` for addresses, paths, keys and passwords: update the screen at once, save on blur or Enter. Switches and selects save at once. Validate addresses before saving and show the message under the field with `aria-describedby` and `aria-invalid`.
7. Give the phone Settings navigation card compact padding.

**Tests**: no save before load; `pagehide` sends pending values; retry timing with fake timers; `flush` rejects; a half-typed address is not sent.

### f4. Artists page

**Problems**: actions have no error handling (`toggleSub` 146, `toggleNotify` 152, `ignoreOne` 168, `bulkSubscription` 195, `bulkIgnore` 223, `startRefresh` 333, `addByLink` 340). `pollScan` (271) and `pollRefresh` (294) stop for good after one failed request and keep running after leaving the page. The progress spinner still turns after an error or the end. The table is 7 px wider than a phone, and "Swipe sideways to see more columns" shows even while loading. Filter inputs and selects have no names, `CountHeader` (822) is a focusable `<span>`, and the "All" page size draws 2,500 rows. In `MergeSelected.tsx` an effect on `rows` resets the user's choice of which artist to keep whenever data refreshes in the background. Merging cannot be undone.

**Do**
1. Use `optimistic` and `toastError` for every action, and invalidate the matching queries. Ignore keeps its undo toast.
2. Replace both polls with `useQuery` and a `refetchInterval` that is on only while running. It survives failures and stops on unmount. Show a spinner only while running, a check or an alert icon at the end, inside `role="status"`.
3. Use `PageState`. Show the swipe hint only when the table is measured as wider than its box (`ResizeObserver`). Reduce phone padding or drop one column so that no hint is needed at 390 px.
4. Phone toolbar: search on its own row; filters, sort and scan actions behind one "Filters" button with a count of active filters. Two rows at most.
5. `aria-label` on the search box, selects and row controls ("Follow Radiohead"), `aria-pressed` on toggle buttons, `aria-sort` on sortable headers. Make `CountHeader` a real button with the explanation in a tooltip that also opens by tap.
6. `BoxCheck`: keep the 16 px box and make its label or wrapper at least 32 by 32 px on phones and 24 px on desktop.
7. Drop "All" from the page sizes and add 200. Treat a stored "All" as 200.
8. `MergeSelected`: set the default choice when the dialog opens or the selected ids change, not when row data refreshes. The confirm text names both artists and says it cannot be undone.

**Also** (from phase 2, b7): `POST /api/artists/add` now answers with `status`: `new`, `followed_again` or `already`. Say "You already follow X" for `already` instead of "Now following".

**Tests**: a failed follow rolls back; polling goes on after one failure and stops on unmount; a refetch while the merge dialog is open keeps the choice.

### f5. Artist page

**Problems**: `changeSub` (595), `setNotInterested` (603), `toggleOwned` (623), `refresh` (677) and `bulkOwned` (395) have no error handling, and `bulkOwned` sends one request per album. On phones the tables are 593 to 727 px wide in a 358 px space. The page has its own Follow buttons, one of them a white filled "Notifying". The merge dialog (`MergeTools`, 969) has a weak warning, calls `window.location.reload()`, which stops the music, and shows late answers for an artist no longer chosen. There is an unnamed link, controls under 24 px, a long biography pushing the albums down, and a raw timestamp such as "checked 2026-11-14 21:05:01".

**Do**
1. `optimistic`, `toastError` and `PageState` as in f4, with the not-found variant for a 404 or a non-numeric id.
2. Bulk owned: add `POST /api/artists/<id>/albums/owned/bulk` (`{items: [...], owned: bool}`, one transaction, at most 1,000 items) next to `api_set_album_owned` in `app/routes/discography.py:297`, with a pytest. One toast with "Undo".
3. Phone tables: below 40rem show title, year and ownership only. Put the other columns on a second line in muted text and the actions in the "…" menu. No sideways scrolling. Keep the full table from `sm` up.
4. Use `FollowControl`.
5. Merge: `AlertDialog` that names both artists, says what moves, and says that it cannot be undone. The confirm button is destructive. Ignore answers for an older request. Afterwards invalidate queries and navigate; never reload the page.
6. Clamp the biography to 4 lines with a "Read more" button (`aria-expanded`). Show times as "checked 3 days ago" in a `<time dateTime>`.
7. Name the unnamed link and all filters. Keep the space for the picture while it loads.

**Tests**: bulk uses one request and undo sends the opposite; a late compare answer is ignored; a failed "owned" toggle rolls back.

**Also** (from f2 and phase 2): the page still shows "Loading..." for an artist that does not exist: use `PageState` with `notFound`, and handle an id that is not a number. The discography call can answer 503 with a message that the list is being fetched in the background: show it with a "Try again" button and keep any list already on screen.

### f6. Album and Following pages

**Problems**: `AlbumDetail.toggleFollow` (94) ignores errors and uses its own button. `Following.unfollow` (53) has no undo and no error handling. Both show "Loading..." for ever on failure. The filter on Following has no label.

**Do**: use `PageState`, `optimistic`, `toastError`, `FollowControl` and labels as in f4. Unfollow removes the row at once and shows "Unfollowed Radiohead" with "Undo", which restores the earlier notify state too. Keep one filled button on the album page and make the rest outline or put them under "…". Heading levels go h1, then h2.

**Tests**: undo restores both follow and notify; a failed unfollow puts the row back in the same place.

**Also** (from f8): `AlbumDetail.tsx` still sets `localStorage.missingTab` before linking to `/missing`. Link to `/missing?tab=downloads` instead. `DataTable`, `BoxCheck` and `TableActionBar` changed in f4: check that Following still looks right with them.

### f7. Upcoming and calendar

**Problems**, confirmed on screen at 390 px: a row has 150 px artwork plus a column of service icons, which leaves about 55 px for text, so titles break into one word per line. All rows are drawn at once. The phone toolbar takes three rows. The play button group (`HypeButtons`, 55) is unlabelled. Headings jump from h1 to h3. In `RelView.Calendar` (146) the `DayButton` is defined inside the component, so React may recreate every day button on each render and drop keyboard focus.

**Do**
1. Phone row: 72 px artwork (`size-18`), then title (2 lines), artist and type, with one play button and the "…" menu at the right. Service links go inside that menu on phones; keep the icons from `sm` up. The title gets at least 180 px at 390 px, and at least 120 px at 320 px.
2. Use `useDrawnRows` like Discover. Jumping to a date must still work: draw up to the target first.
3. Phone toolbar: one row with the view toggle, a "Filters" button and play. Put the "Continue" switch in the same place as on Discover.
4. Date groups are `h2`. Label the play controls "Play previews of upcoming releases" and so on.
5. Move `DayButton` to module level and pass data through context or props. First check with a test that focus is really lost; if not, leave it and say so.
6. Use `PageState`. Show partial dates ("March 2027") when `date_precision` is present, in a group at the end of that month.

**Also** (from phase 2, b2): the API now sends `date_precision` with each release. Show "March 2027" or "2027" for partial dates instead of the last day of the period (fix `formatDate` in `src/lib/format.tsx`, which turns `2027-03` into "Mar 1, 2027", and the callers that format `normalized_date`), and do not place them on a single day in the calendar.

**Tests**: focus stays on a calendar day after a re-render; only the first 30 rows are drawn, and jumping to a later date shows it.

### f8. Missing, Wanted, downloads, artwork review

**Problems**: "Rescan" on Missing only loads the list again. Its tab is kept in `localStorage`, so links and the Back button lose it. The tab says "38214" while the page says "of 19641". Every row has a filled "Grab" button. A failed load says nothing is missing. `ArtworkReview` says "No artists left" while loading. Wanted has no error state, and active rows use `bg-primary/10 ring-primary/40` instead of brand tokens.

**Do**
1. Put tab and filters in the URL (`?tab=incomplete&q=`), with `localStorage` only as the first default. Use `replace` while typing and `push` for tabs.
2. Name the button for what it does: "Refresh list". If a library scan is wanted, offer "Scan library" in the "…" menu with the existing scan call.
3. Show both numbers with separators, "19,641 of 38,214 shown", and a "Clear filters" button. Use phase 2's `total` and `filtered` when present, otherwise the present fields. Show "Updating…" when `rebuilding` is true.
4. "Grab" in rows is `outline`. Type badges use normal case ("Album").
5. `PageState` for Missing, Wanted, downloads and artwork review. Active rows use `bg-brand-muted` with a brand marker. Replace the shadow at `WantedList.tsx:101`. Show why a Wanted item failed when the API gives a reason.
6. Label the filter inputs. Use `optimistic` for removing from Wanted, with undo.

**Also** (from phase 2, b3): Wanted rows now carry `attempts`, `next_attempt_at` and `last_error`. Show the reason and the next try on a row whose notification failed, and add the fields to `types.ts`.

**Tests**: the tab survives reload and Back; a failed load does not say "nothing missing"; clear filters.

### f9. Discover

**Problems** (`discover/index.tsx`, `SimilarArtists.tsx`, `AgendaRow.tsx`, `LastfmTab.tsx`): rows use the index as key, so an open menu or state moves to another release after filtering. A request in flight on leaving starts a new `pollTimer`, so polling never ends. One failed poll stops updates for good. "Failed to load." has no retry. Source errors are only in a `title`. The empty message blames the sources when filters hide everything. `follow` ignores errors. Headings jump from h1 to h3. Four genre inputs have no name. The refresh in `SimilarArtists` runs only when `enrichDone % 25 === 0` is seen exactly. `infoChain` waits behind one hung request. On desktop the toolbar is pushed right with an empty left side.

**Do**
1. Stable keys: MBID, otherwise source plus normalised artist and title.
2. Poll through `useQuery` with `refetchInterval` while the server says it is refreshing: 3 seconds, then slower up to 15 seconds, continuing after errors, ending on unmount.
3. Use `PageState`. Tell apart "No source has answered yet", "These filters hide all 214 releases" with "Clear filters", and "Nothing new".
4. Status line: "2 of 9 sources failed" as a button that opens a small list with each source, the reason, and "Try again".
5. Use `optimistic`, `toastError` and `FollowControl` in all three tabs. Active rows use brand tokens; remove `shadow-md` from rows.
6. Headings: sections and dates are `h2`. Label "Genres" and "Hide genres", including the comboboxes' hidden inputs. If the hidden input comes from the library, give it `aria-hidden` and `tabIndex={-1}`.
7. `SimilarArtists`: refresh when at least 25 more are done than at the last refresh, and at the end. Run info requests at most 3 at once with a 10-second timeout each.
8. Align the desktop toolbar to the left edge of the list. Two toolbar rows at most on phones.

**Tests**: no request after unmount; polling recovers after a failure; the filtered-empty message; an open row menu stays with its release when the list changes.

**Also** (from f7): the cutoff for past weeks in `discover/index.tsx` treats a partial date as the first day of its period. Use the helpers in `lib/dates.ts`.

### f10. Player

**Problems** (`PreviewPlayer.tsx`): playback stops on a dead track or a failed lookup. The player has no region label. The single-key shortcuts cannot be turned off (WCAG 2.1.4). The page spacer is a fixed `h-28`, whatever the player's height. Several buttons are under 24 px.

**Do**
1. On `error`, a YouTube error event, a failed lookup, or 12 seconds without playback starting: mark the track unavailable, show "Couldn't play <title>, skipping" once, and go on. Stop after 5 failures in a row with "Nothing could be played. Check your connection." Do not skip while the browser is offline or autoplay is blocked; show the play button instead.
2. `<section aria-label="Music player">`. Announce track changes in a polite live region, throttled.
3. Add a switch "Keyboard shortcuts" under General in Settings, stored with the other preferences in `lib/playPrefs.ts`, on by default. Ignore shortcuts while focus is in an input, select, textarea, `[contenteditable]`, menu or dialog, and when Ctrl, Alt or Meta is held. List the shortcuts next to the switch.
4. Measure the player's height with `ResizeObserver` into `--player-h`, and use it for the spacer and `TableActionBar`.
5. Buttons get a 32 px hit area, 44 px for play and next on phones.
6. Clear timers and listeners on unmount.

**Tests**: skip on error; stop after 5; shortcuts off; no shortcut while typing.

### f11. Login, setup and settings sections

**Problems**: when the sign-in state cannot be loaded, Login says "No sign-in method is turned on. Set SMT_AUTH_MODE=local", which is wrong and alarming, and Setup shows a blank page. `Setup.go`, `Setup.finish`, ending a session, creating or deleting a token, "Run setup again" and the calendar reset have no error handling. `window.confirm` is used in `SecuritySection.tsx:159,310` and `SystemSection.tsx:113,129,160`. The import warning says it replaces all data even when sections are unticked. Library test errors are cut off, with the full text only in `title`. The digest preview loads again after a fixed 1.5 seconds. The calendar address field has no label.

**Do**
1. Login and Setup use `PageState` for a failed state request. Show the "no sign-in method" text only when the server really said so.
2. `toastError` for every action listed. Disable buttons and show progress while a request runs.
3. Replace each `window.confirm` with `AlertDialog`. The button names the action ("Turn off sign-in", "Delete token") and the text names the thing and the result.
4. Import: read the file name first, list the ticked sections in the dialog ("This replaces your artists and settings. Your Wanted list stays."), do nothing with no section ticked, and show the server's message about skipped keys.
5. Show the whole test or scan error, wrapping, in an `Alert` under the row, with a copy button.
6. Reload the digest preview after the settings save finishes, using `flush()`.
7. Label the calendar address and give it a copy button through `copyText`.

**Also** (from phase 2, b6): a full music-folder scan that would remove a large part of the library now stops with the status `warning` and a message. Show that message and a "Remove them anyway" button, behind a confirmation, that calls the same scan with `?confirm_removals=1`. Read `app/scans.py` and `app/routes/library.py` for the exact answer.

**Tests**: Login with a failed state request; the import dialog text for three combinations; a deleted token fails and stays listed.

**Also** (from f2 and f3): Login and Setup have no skip link; add the one from `Layout`. `SettingsGate.tsx` has its own load error: use `PageState`.

**Also** (from f4 and f8): in the setup wizard at 390 px, the "Quick scan" button runs out of the library card.

### f12. Tokens, surfaces and motion

**Problems**, measured: input and border outlines are 1.26:1 to 1.39:1 against the background, below the 3:1 that WCAG 1.4.11 asks for input edges. Light `brand` text on `brand-muted` is 4.48:1. The `theme-color` meta tag is black in light mode. Shadows above `shadow-sm` sit on app surfaces (`PrewarmNotice.tsx:49`, `TableActionBar.tsx:25`, `WantedList.tsx:101`, `Upcoming.tsx:232`, `AgendaRow.tsx:145`, `LastfmTab.tsx:289`, `SimilarArtists.tsx:308`). "New" badges use `primary` instead of `brand`. `DESIGN.md` says there are seven Settings sections; there are eight.

**Do**
1. `shadcn.css`: make `--input` reach 3:1 in both themes (`oklch(0.66 0 0)` light and `oklch(1 0 0 / 38%)` dark are calculated to pass; confirm on screen). Leave `--border` as it is: dividers are decoration. If plain cards and tables use `--input`, switch them to `--border` so the page does not get heavier.
2. Light `--brand`: darken slightly to `oklch(0.51 0.14 240)` (calculated: 4.65:1 on `brand-muted`), so it passes 4.5:1 on `brand-muted` and on the background. Check the brand marker and focus ring.
3. Update `theme-color` when the colour mode changes, from the real background colour.
4. Remove the shadows listed that are still there; use a border and the `card` or `popover` background. Newness is always `brand`.
5. `prefers-reduced-motion`: cover smooth scrolling, sheet and accordion movement and the player, not only CSS animations.
6. Update `DESIGN.md`: sections, `PageState`, the phone row pattern, the outline rule, `--player-h`.

**Check**: write a small script for the contrast of each text token on each surface and of inputs on the background, in both themes, and put its table in your report.

**Also** (from f10): the footer in `Layout.tsx` adds `--player-h` on phones on top of the player's own spacer, which leaves a blank strip at the end of the page. Keep one.

**Also** (from f5, f6 and f9): `follow()` in `discover/index.tsx` does not take the artist out of `justFollowed` when the request fails. `DataTable` rebuilds its cells on every render, so a row checkbox can lose keyboard focus when it is toggled: give the cells stable components. `FollowControl` is 24 px high in a narrow window with a mouse; that meets the limit, leave it.

### f13. Whole-app check at both sizes and themes

Run the built app on a temporary database with sample data. Visit every page and Settings section at 1280, 390 and 320 px, light and dark. For each page record: sideways scrolling, controls without a name, controls under the size limits, heading order, console errors, and a full pass with the keyboard only. Then stop the server and check every page's error state. Fix small problems here. Report larger ones instead of starting them. Run `~/.claude/skills/impeccable/scripts/impeccable detect frontend/src` and on the running pages. Attach the list and before/after screenshots of Upcoming, the artist page and Missing at 390 px to the report. Do not commit the screenshots.

## Questions and answers

Each has a default, so building can start without an answer.

1. **May f1 add three test-only packages** (`@testing-library/react`, `@testing-library/user-event`, `jsdom`)? They do not end up in the app. Default: yes.
2. **Artwork on phone rows shrinks from 150 to 72 px (f7).** Default: yes, because titles are unreadable otherwise.
3. **Remove "All" from the Artists page sizes (f4)?** Default: yes, 200 becomes the largest.

## Log

- 2026-12-23 planning: written from the audit of `cd634e2`, with screenshots of 8 pages at 1280 and 390 px, and 4 of them in light mode.
- 2026-12-25 15:58 f1 building while phase 2 is in QA
- 2026-12-25 16:05 f1 merged; f2, f3, f10 building
- 2026-12-25 16:13 f2, f3, f10 built; checkers running
- 2026-12-25 16:18 f2, f3, f10 merged; f4, f7, f8 building
- 2026-12-25 16:24 f4, f7, f8 built; checkers running. Follow-ups added to f6, f9 and f11
- 2026-12-25 16:26 f4, f7, f8 merged (f7 after one missed date in Discover was fixed); f5, f6, f9 building
- 2026-12-25 16:36 f5, f6, f9 built; checkers running
- 2026-12-25 16:38 f5, f6, f9 merged; f11 building
- 2026-12-25 16:46 f11 merged after adding tests for confirmed removals and restore warnings; f12 started
- 2026-12-25 16:52 f12 merged; missing ListenBrainz icons added; f13 started, with criteria QA beside it
- 2026-12-25 17:46 f13 merged with the fixes from QA part A (sign-out error, year-only releases, Discover rows on phones, no retry on 4xx); final QA running
- 2026-12-25 19:42 QA recheck passed after two fix rounds; summary written
