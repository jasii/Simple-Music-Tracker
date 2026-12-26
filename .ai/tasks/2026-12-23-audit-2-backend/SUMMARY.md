# Summary: audit phase 2, backend reliability and speed

Finished 2026-12-25. All 15 criteria pass. QA found three faults on the way (long page waits, Japanese and Cyrillic titles taken for each other, date labels); the first two are fixed here and the labels moved to phase 3, step f7. 613 backend tests pass.

## What changed

- **Release dates:** a date of `2027-03` or `2027` counts as out only when that month or year has ended.
- **Background jobs:** one failing scheduler task no longer stops the rest. Failed release and Wanted notifications are retried after 15 minutes, 1 hour, 6 hours, then daily, 10 times at most, and only to the service that failed. Two grab passes never run together.
- **Downloads:** a job interrupted by a restart is marked failed instead of "searching" for ever. Soulseek folders are ranked by title match, then track count, then format.
- **Library:** a full scan removes albums that were deleted from the music folder. A scan that would remove a large part of the library stops and warns.
- **Artists:** merging keeps links, history, genres and the image, and a later scan does not bring the old name back. Unfollowing keeps covers that something else uses.
- **Speed:** Missing answers from stored data while it rebuilds (about 10 ms with 20,000 rows). Discover is built once and reused. A page waits at most 20 seconds, all calls together, for outside rate limits.
- **Security:** turning sign-in off, creating an API token and downloading a backup with passwords ask for the password.
- **Settings:** one app address, moved over from the two old settings.

## Decisions worth knowing

- **API tokens can no longer download a backup that holds passwords.** A script needs `GET /api/backup?secrets=0`.
- "Tell me as soon as it is found" still fires at once for a release with only a month or a year; the message names the month or year.
- The first quick scan after the upgrade runs as a full scan.
- The weekly digest and the scan and download notices are sent once, without a retry.
- An artist with thousands of records (a classical composer) can take longer than a page may wait. The list is then fetched in the background and is there on the next visit.

## Not checked

Real MusicBrainz, Soulseek, ntfy and Discord servers were replaced by stand-ins.
