# Login, optional OIDC, and a first-run setup wizard

Status: in progress (owner approved all steps and the default decisions, 2026-11-14)
Written: 2026-11-14, against `main` at `8f91cf2`.
Intended implementer: one step per session and commit.

## Why

The repo and image are public now, so strangers will run this. Today the app
is open by default. The only protection is an optional shared access token
(`SMT_AUTH_TOKEN` / the `auth_token` setting, `app/access.py`): no username,
no way to set it from the UI, no rate limit on guesses, a one-year cookie
that cannot be revoked short of changing the token, and no single sign-on.
A new user also lands on an empty Upcoming page with no hint that they need a
library source and a Last.fm key before anything works.

## What exists and is kept

- `app/access.py`: the `before_request` guard, the open-route list
  (`/api/health`, `/calendar/<token>.ics`, static files), the `Origin` /
  `Referer` cross-site check, `_safe_next`. The guard stays the single place
  that decides who gets in; this plan replaces what it checks.
- `SMT_AUTH_TOKEN` keeps working as a bearer token for scripts.
- `app/secrets_policy.py`: secrets leave the server masked. New secrets
  (OIDC client secret) join `_FIXED`.
- `app/netguard.py` for outbound address checks.
- Plugin test endpoints the wizard reuses: `POST /api/plugins/<kind>/<key>/test`,
  `/api/health/lastfm-key`, `/api/health/lastfm-user`,
  `POST /api/plugins/library/<key>/scan`, `POST /api/import`.

## Design

### Accounts

- New table `users` (`id`, `username` unique and case-insensitive,
  `password_hash` nullable, `oidc_issuer`, `oidc_subject`, `created_at`,
  `last_login_at`). The app stays single-owner: the wizard creates one
  account and there is no user management screen. The table allows more
  later without a migration.
- Passwords: `werkzeug.security.generate_password_hash(pw, "scrypt")`.
  Werkzeug ships with Flask, so there is no new dependency. Length 10 to 256
  characters, no composition rules. The upper bound stops a huge body being
  used to burn CPU in the hash.
- Unknown username still runs one hash comparison against a fixed dummy
  hash, so response time does not reveal which usernames exist. The error is
  always "Wrong username or password".

### Sessions

- New table `sessions` (`id`, `user_id`, `token_hash`, `created_at`,
  `last_seen_at`, `expires_at`, `user_agent`, `ip`, `method` = `password` or
  `oidc`). The cookie holds 32 random bytes (`secrets.token_urlsafe`); the
  table holds only its SHA-256, so a copy of the database is not a set of
  live logins.
- Cookie: `HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` when the request is
  HTTPS. Named `__Host-smt_session` over HTTPS and `smt_session` over plain
  HTTP (the `__Host-` prefix is refused by browsers without `Secure`).
- Lifetime: 30 days since last use, 90 days absolute. `last_seen_at` is
  written at most once a minute per session so page loads do not each cost a
  write. "Remember me" off gives a browser-session cookie and a 12 hour
  idle limit.
- A new session id is issued at login (no fixation). Changing the password
  or turning off a sign-in method deletes every other session.
- Expired rows are removed by the existing scheduler's daily pass.

### Guessing limits

- Per client address and per username: 5 failures free, then a wait that
  doubles from 1 second to 15 minutes; success clears the count. Kept in
  memory (one gunicorn worker) with the lock that implies. Responses are 429
  with `Retry-After`.
- The client address is only trustworthy behind a proxy if the proxy is
  declared. Add `SMT_TRUSTED_PROXIES` (count, default 0) and apply
  `werkzeug.middleware.proxy_fix.ProxyFix` with it. With 0, forwarded
  headers are ignored for the address, for `is_secure`, and in `_same_site`
  (which today trusts `X-Forwarded-Host` from anyone: fix that here).

### Sign-in modes

Setting `auth_mode`: `none`, `local`, `oidc`, or `local+oidc`. Environment
`SMT_AUTH_MODE` wins over the setting, so a locked-out owner can set
`SMT_AUTH_MODE=none` or `local` and restart.

- `none` is an explicit choice in the wizard ("No login: I use a reverse
  proxy with its own sign-in, or this never leaves my machine"), never the
  silent default for a new install.
- `oidc` alone can only be chosen from a session that itself signed in
  through OIDC, so the setting is proven to work before passwords go away.

### Scripts and API tokens

- `Authorization: Bearer <token>` accepts `SMT_AUTH_TOKEN` as today, plus
  named tokens from a new `api_tokens` table (`name`, `token_hash`,
  `created_at`, `last_used_at`), made and revoked in Settings. A token is
  shown once, at creation.
- Migration: a stored `auth_token` setting becomes a row named "Access token
  (migrated)" and the setting is removed. Its old cookie stops working; the
  owner signs in again.
- Bearer requests skip the cross-site check's cookie concerns but not the
  check itself (header-less requests already pass it).

### OIDC (optional)

- Authorization code flow with PKCE (S256), `state` and `nonce`. The three
  values live in a short-lived (10 minute) signed, `HttpOnly` cookie scoped
  to `/auth/oidc`, so nothing is stored server-side before sign-in.
- Library: **joserfc** (the Authlib project's JOSE library; `authlib.jose`
  is deprecated in its favour), with `cryptography`. ID token
  signature and claim checking (`iss`, `aud`, `exp`, `nonce`, `azp` when
  present) is exactly the code not to write by hand. `alg=none` and
  symmetric algorithms are refused.
- Settings (Settings > Security > Single sign-on): issuer URL, client ID,
  client secret (secret), scopes (default `openid profile email`), button
  label (default "Sign in with SSO"). Endpoints come from
  `<issuer>/.well-known/openid-configuration`, cached for an hour; JWKS is
  refetched once on an unknown key id.
- The issuer is usually on the LAN (Authentik, Authelia, Pocket ID,
  Keycloak), so its address is *not* passed through `netguard`. Only a
  signed-in owner can set it, and it must be `https://` unless the host is
  private or loopback.
- Redirect URI: `<base>/auth/oidc/callback`. `<base>` is the new
  `SMT_BASE_URL` / `base_url` setting when set, otherwise the request's own
  scheme and host (correct once `SMT_TRUSTED_PROXIES` is right). The
  settings page shows the exact URI to paste into the provider.
- Who gets in: the account stores `(issuer, subject)`. Linking is done from
  a signed-in session ("Connect SSO" runs the flow and stores the pair).
  A sign-in whose pair matches no account is refused with a plain message;
  email is never used to match, because providers let users change it. The
  one exception is the wizard: on a new install the owner may create the
  account by SSO, after the setup code (below) and after entering the
  provider details there.
- Sign-out ends the local session only. If the provider publishes
  `end_session_endpoint`, a "Also sign out of <label>" link is shown.
- "Test" button: fetches discovery and JWKS and reports what it found,
  before the owner depends on it.

### First run: who may create the account

A new install that is reachable before the owner gets to it would otherwise
hand the account to whoever arrives first. So account creation needs a
**setup code**: 8 characters, generated on first start, written to the log
(`docker logs`) and to `/data/setup-code.txt` (mode 600), or preset with
`SMT_SETUP_CODE`. It is deleted once an account exists or `none` is chosen.
Attempts are limited like logins.

"New install" means: no `users` row, `auth_mode` unset, and `setup_complete`
unset. Until setup ends, every API route except `/api/setup/*`,
`/api/auth/*` and `/api/health` answers 401, so the half-configured app
does not serve data.

### Existing installs (upgrade path)

A database that already has artists but no `users` row is an existing
install. It keeps working exactly as before the upgrade (`auth_mode` is
treated as `none`, `setup_complete` as true) and shows a dismissible banner:
"This app has no login. Set one up." linking to Settings > Security. No
setup code is needed there: the person is already inside an open app, and
the cross-site check covers forged requests. If `SMT_AUTH_TOKEN` or
`auth_token` was set, the app stays closed and the token keeps working at
the sign-in page until an account is made.

### First-run wizard

A full-page flow at `/setup` in the SPA, outside `Layout`. Every step after
the first can be skipped and resumed; progress is the `setup_step` setting.
It reuses the existing settings forms (`PluginFields`, `Secret`,
`LibrarySources`) rather than new ones, so the two never drift apart.

1. **Welcome and setup code.** One field. Says where to find the code.
2. **Sign-in.** Username and password (with confirm), or "Use single
   sign-on" (provider fields, Test, then the flow), or "No login" with its
   warning. On success the browser is signed in.
3. **Your library.** "Restore a backup" (upload to `/api/import`, then jump
   to Done) or pick a source: Navidrome/Subsonic, Plex, or a music folder.
   Fields for the chosen one, **Test** (existing plugin test), then
   **Start scan**, which runs in the background while the wizard goes on.
   The folder option explains the Docker volume it needs.
4. **Last.fm.** API key with a link to where to create one, **Test**
   (`/api/health/lastfm-key`), optional username (`/api/health/lastfm-user`).
   States plainly what does not work without it.
5. **Optional extras.** Collapsed cards, each with Test: download client
   (slskd), notifications (ntfy, Gotify, Discord), FlareSolverr.
6. **Done.** What was set up, what was skipped and where it lives in
   Settings, scan progress, and a button to the home page. Sets
   `setup_complete`.

Settings > System gets "Run setup again", which reopens steps 3 to 6 only.

### SPA changes

- The SPA shell and its hashed assets are served without a session (they
  hold no data). `/login` and `/setup` become React routes outside `Layout`;
  the HTML form in `access.py` goes away.
- `GET /api/auth/state` (open) returns `{mode, signed_in, username,
  needs_setup, oidc: {enabled, label}}`. `App.tsx` reads it before rendering
  routes: setup needed goes to `/setup`, signed out goes to
  `/login?next=...`.
- `api.ts`: any 401 clears the query cache and goes to `/login?next=`.
  `sw.js` must not cache `/api/*` or serve a cached page for `/login`;
  verify and fix.
- Settings > Security (new section): change password (asks for the current
  one), active sessions with "Sign out" per row and "Sign out everywhere
  else", API tokens, sign-in mode, single sign-on, the base URL.
- Header: account menu with the username and "Sign out".

### Smaller hardening that belongs with this

- Auth responses carry `Cache-Control: no-store`.
- All HTML responses get `X-Frame-Options: DENY`,
  `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`.
- Sign-ins, failures, lockouts, password and mode changes are logged
  (`app.auth` logger) with address and username, never the password or
  token.
- Backups (`/api/backup`) leave out `users`, `sessions` and `api_tokens`,
  and import never writes them: restoring someone's backup must not install
  their login.
- Recovery without the UI: `python -m app.auth reset-password <username>`
  (run with `docker exec`) and `SMT_AUTH_MODE`. Both documented.

## Not in this plan

Multiple users and roles, two-factor codes (use the OIDC provider's),
passkeys, trusting a proxy's `Remote-User` header, back-channel logout.

## Rules for every step

1. One commit per step, stacked on one branch `auth/login-first-run` cut
   from `main`. No push or merge without the owner saying so.
2. Each step ends with `pytest -q`, `ruff check app tests`, and in
   `frontend/`: `npx tsc -b`, `npx eslint .`, `npx vitest run`,
   `npx vite build`; then the `smt-dev` container rebuilt and checked by
   hand in a browser.
3. Never test against `data/tracker.db` destructively. Wizard and first-run
   work uses a throwaway database (`SMT_DB_PATH` to a temp file, second
   container on another port).
4. A step that grows past its description stops and reports.

---

## Step 1: accounts, sessions and the guard (backend)

**Do.** New `app/auth.py` (users, password hashing, sessions, limits, CLI)
and `app/routes/auth.py`. Tables `users`, `sessions`, `api_tokens` in
`db.py` with the `auth_token` migration. `access.py` guard checks session
cookie, then bearer tokens, by `auth_mode`. `ProxyFix` behind
`SMT_TRUSTED_PROXIES`; `_same_site` stops trusting forwarded headers
without it. Endpoints: `GET /api/auth/state`, `POST /api/auth/login`,
`POST /api/auth/logout`, `POST /api/auth/password`,
`GET/DELETE /api/auth/sessions`, `GET/POST/DELETE /api/auth/tokens`.
Backup export and import skip the three tables. Session cleanup in the
scheduler. The old `/login` form still works in this step so the app is
never unusable between commits.

**Accept when.** Tests cover: a correct login sets a cookie whose value is
not in the database; wrong password and unknown user give the same answer;
the sixth failure in a row is 429 with `Retry-After`; an expired or deleted
session is 401; a password change ends other sessions; bearer works for the
env token and a named token, and a revoked one is 401; `auth_mode=none`
behaves as today; an existing-install database (artists, no users) stays
open; forwarded headers are ignored with `SMT_TRUSTED_PROXIES=0`; a backup
contains no user, session or token rows.

## Step 2: sign-in page and Settings > Security (frontend)

**Do.** `/login` React page, the `auth/state` gate in `App.tsx`, 401
handling in `api.ts`, service worker check, account menu, the Security
section (password, sessions, tokens, mode, base URL), the no-login banner
for existing installs. Remove the HTML form from `access.py`. Follow
`DESIGN.md`.

**Accept when.** In a browser: sign in, sign out, a deep link survives the
round trip through `/login?next=`, a session ended from another browser
lands the first one on `/login` at its next request, a token made in
Settings works with `curl`. Works at phone width.

## Step 3: setup code and the account step

**Do.** Setup code generation, logging and file; `needs_setup` detection;
`POST /api/setup/code`, `POST /api/setup/account`, `POST /api/setup/skip-login`;
the API lock while setup is pending; `/setup` route with steps 1 and 2
(password and no-login paths; the SSO choice is shown disabled until
step 5).

**Accept when.** Tests: on an empty database every data route is 401 and
`/api/setup/account` without the right code is 403; the code is rate
limited; with the code an account is made, the code file is gone and a
second call is refused. By hand: a fresh container shows the wizard, the
code from `docker logs` works, and the real dev database is untouched and
unprompted.

## Step 4: wizard service steps

**Do.** Steps 3 to 6 of the wizard, reusing the settings forms; restore
from backup; `setup_step` resume; "Run setup again" in Settings > System;
README "First-time setup" rewritten around the wizard with new screenshots
(real hostnames and usernames blurred before they are committed).

**Accept when.** By hand on a throwaway database: each source type can be
entered, tested (a wrong password shows the plugin's own error), and
scanned; closing the tab mid-way and returning resumes at the same step;
skipping everything still reaches a working, empty app; a restored backup
lands on Done with its artists present.

## Step 5: OIDC

**Do.** Add `joserfc` and `cryptography` to `requirements.txt` (done instead of Authlib, see above). `app/oidc.py` (discovery
cache, flow, token checks) and routes `GET /auth/oidc/start`,
`GET /auth/oidc/callback`, `POST /api/auth/oidc/test`,
`POST /api/auth/oidc/unlink`. Single sign-on card in Settings > Security
with the redirect URI to copy, Test, Connect and the "SSO only" switch.
Button on `/login`. SSO path in wizard step 2.

**Accept when.** Tests against a fake provider in the test process (a
local key pair signing ID tokens): a good token signs in; wrong `nonce`,
wrong `aud`, wrong `iss`, expired, unsigned (`alg=none`) and
unknown-subject tokens are each refused; a callback with a mismatched
`state` or without the flow cookie is refused; "SSO only" cannot be set
from a password session. By hand: the full flow against a real provider
on the homelab (the owner picks which), through its reverse proxy with
`SMT_TRUSTED_PROXIES=1`.

## Step 6: headers, docs, review

**Do.** The response headers above. README Security section rewritten
(modes, setup code, recovery, proxies, OIDC provider examples for
Authentik and Pocket ID). `docker-compose.example.yml` gains the new
variables, commented. Run `/security-review` on the whole branch range and
fix what it finds.

**Accept when.** The review has no open high or medium findings, and a new
user can go from `docker run` to a scanned library using only the README.

---

## Decisions for the owner

Each has a default the steps above already assume; say so to change one.

1. **Setup code on first run.** Assumed: required. The alternative is an
   open first run (simpler, but whoever reaches a fresh install first owns
   it).
2. **One account.** Assumed: single owner, no user management.
3. **Existing installs stay open after upgrade**, with a banner. The
   alternative is forcing account creation at the next visit.
4. **Authlib for OIDC** (adds `authlib` and `cryptography` to the image).
5. **Named API tokens** in Settings, alongside `SMT_AUTH_TOKEN`.
