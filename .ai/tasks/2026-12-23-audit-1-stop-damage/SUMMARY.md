# Summary: audit phase 1, stop data loss, broken pages and security holes

Finished 2026-12-25. QA passed all 20 criteria. 409 backend and 23 frontend tests pass (188 and 7 before).

## What changed

- **Data:** the database is checked at startup and daily. A damaged `json_cache` repairs itself, and other damage is shown under Settings > System. A dated snapshot is written to `backups/` each day (newest 3 kept). Restoring a backup checks the whole file first, takes a copy, and applies in one transaction. An empty answer from Plex, Subsonic or the music folder no longer wipes that library.
- **Fixed:** Settings > Metadata order, JSON errors for the API, covers hidden for days after a short DNS outage, Discover sources scraped on every poll, titles such as "Left Behind" cut at "ft", webhook bodies with quotes, ntfy titles in Japanese.
- **Security:** Content-Security-Policy, HSTS and a host name check in sign-in mode `none`; every user-supplied address is checked before it is fetched; secrets are masked in errors and logs; a better sign-in limiter; Vite upgraded; the GitHub image is published only after tests pass; the image has a health check.

## Decisions worth knowing

- An `SMT_AUTH_TOKEN` shorter than 32 characters stays behind the sign-in limiter. Longer ones and stored API tokens keep working while an address is limited.
- `SMT_ALLOWED_HOSTS` is new. It matters only in sign-in mode `none` behind a public host name.
- The Vite dev server listens on this machine only. Use `SMT_DEV_HOST=1` to open it to the network.
- A restore is refused while the database itself is damaged outside the cache. Go back to a snapshot by hand in that case (see README).
- A restore does not bring back the automatic-grab history, so a release may be offered for grabbing again.
- The player's icons are now built in; they used to load from an outside site.

## Not checked

The GitHub workflow has not run yet. ntfy was tested against a stand-in, not a real server. A YouTube track was not played through the interface.
