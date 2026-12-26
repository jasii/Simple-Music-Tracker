# Summary: audit phase 3, usability and appearance

Finished 2026-12-25. All 16 criteria pass; criterion 8 was reworded for the sign-in and setup pages. QA failed six criteria (1, 8, 9, 10, 13 and 16) before the fixes below. 619 backend and 135 frontend tests pass.

## What changed

- **Failures are shown.** A failed write says so and the screen goes back to what the server has. A page that cannot load offers "Try again" instead of claiming there is nothing. A failed sign-out says that you are still signed in.
- **Settings** cannot be edited before they load, save on leaving the page, and retry a failed save.
- **Phones:** no page scrolls sideways at 390 px, Upcoming and Discover rows give titles room, and the tab bar keeps its order.
- **Keyboard and screen readers:** a skip link, one heading per page, names on controls, page names in the browser tab.
- **Size and contrast:** controls are at least 24 px on desktop and 32 px high on phones. Text reaches 4.5:1 and field outlines 3:1 in both themes. Some light theme colours are a little darker for this.
- **Player:** skips a track that will not play and says so. Single-key shortcuts can be turned off.
- **Dates:** a release known only by month or year shows as "March 2027" or "2027" and is no longer missing from Upcoming.
- **Blank page after quick reloads:** the service worker no longer relays API calls. Quick-reload test: 2 blank pages in 35 loads before, none in 89 after, and none in QA's own 43.

## Decisions worth knowing

- The tables in Settings > Sources and System scroll inside their own box on phones.
- The follow button is 24 px high in a narrow window used with a mouse; on touch screens it is 32 px.
- `npx vite` listens on this machine only. To open it from another computer: `SMT_DEV_HOST=1 npx vite --port 5173`, by IP address.

## Known and left alone

- An open select list has no accessible name of its own; the control that opens it has one.
- The calendar address field on a phone shows only the end of the address.
- While the outside services do not answer, the album page's track list can take up to 20 seconds. The page itself shows at once.

## Not checked

A real phone, Safari, a screen reader, real audio, live music services, and sign-in through SSO.
