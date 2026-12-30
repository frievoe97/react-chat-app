# Chat Application

A small, self-hosted web messenger with a monochrome editorial interface, powered by React + TypeScript + Vite, FastAPI, PostgreSQL, OpenPGP and Docker Compose. Strong typography, a real inbox overview, square message blocks and inverse light/dark themes follow the commissioned design. The app adapts to mobile screens and can be installed as a PWA.

## Screenshots

All screenshots are captured from the running app with disposable example accounts and real, encrypted conversations.

### Desktop

<img src="docs/screenshots/overview.jpg" alt="Desktop inbox overview with actual unread counts and numbered navigation" width="900">

| Light chat | Dark chat |
| --- | --- |
| <img src="docs/screenshots/desktop.jpg" alt="Light group chat with outlined incoming messages and filled outgoing messages" width="460"> | <img src="docs/screenshots/dark.jpg" alt="Dark group chat with inverted message blocks" width="460"> |

| Direct chat & encrypted files | Group management |
| --- | --- |
| <img src="docs/screenshots/direct.jpg" alt="Direct chat with an encrypted file attachment" width="460"> | <img src="docs/screenshots/group-details.jpg" alt="Group details, member roles and ownership controls" width="460"> |

### Login and registration

| Login | Register |
| --- | --- |
| <img src="docs/screenshots/login.jpg" alt="Desktop login with oversized typography" width="460"> | <img src="docs/screenshots/register.jpg" alt="Desktop registration form" width="460"> |

### Mobile

| Login | Register | Inbox | Chat |
| --- | --- | --- | --- |
| <img src="docs/screenshots/mobile-login.jpg" alt="Mobile login in light mode" width="200"> | <img src="docs/screenshots/mobile-register.jpg" alt="Mobile registration in dark mode" width="200"> | <img src="docs/screenshots/mobile-list.jpg" alt="Mobile inbox in light mode" width="200"> | <img src="docs/screenshots/mobile-dark.jpg" alt="Mobile chat in dark mode" width="200"> |

| Dark inbox | Light chat | Group creation |
| --- | --- | --- |
| <img src="docs/screenshots/mobile-list-dark.jpg" alt="Mobile inbox in dark mode" width="220"> | <img src="docs/screenshots/mobile.jpg" alt="Mobile group chat in light mode" width="220"> | <img src="docs/screenshots/new-group.jpg" alt="Create new group dialog" width="360"> |

## Features
- Username-based registration, revocable cookie sessions, profiles, privacy settings and account deletion.
- Direct conversations and groups, targeted authenticated WebSockets, reconnect, presence and typing.
- Inbox overview, direct contacts, on-device archive and persistent light/dark appearance.
- Paginated history, unread counts, delivery/read receipts, replies, edit/delete, reactions and encrypted file attachments (up to 8 MB).
- Client-generated OpenPGP keys: signed/encrypted message bodies and attachments, encrypted private-key backup, separate local encryption passphrase and contact fingerprints.
- Optional browser push (generic notifications without message content); database migrations, automated tests and container builds.

## Run locally with Docker

```sh
cp .env.example .env
# Generate a strong password (e.g. openssl rand -hex 32).
# Fill POSTGRES_PASSWORD and DATABASE_URL in .env.
# DATABASE_URL format: postgresql+psycopg://chatapp:<password>@db:5432/chatapp
docker compose up --build -d
```

Open http://localhost:8080. Register two users in different browser profiles, create encryption keys with **separate passphrases**, and start a chat. The database and API have no host port; only the frontend listens on the loopback interface by default. Alembic runs automatically at backend startup.

For production: use HTTPS in your reverse proxy (e.g. Nginx Proxy Manager), forward WebSocket upgrades to the frontend, set `APP_ORIGINS=https://your-domain.example`, `COOKIE_SECURE=true`, and choose whether to close public registration with `ALLOW_REGISTRATION=false`. If a reverse proxy runs in Docker, attach the frontend to an appropriate shared network instead of exposing the database. Set strong unique database credentials and configure backups. The current realtime hub and rate limiter are intentionally single-process, so run **one backend worker**. Configure rate limits at the reverse proxy too. Do not expose the backend directly.

### Browser push

Optional: generate a VAPID keypair using a trusted Web Push tool. Set `VAPID_PUBLIC_KEY` (base64url public key), `VAPID_PRIVATE_KEY` (private key in pywebpush-compatible base64url form) and `VAPID_SUBJECT` (e.g. `mailto:admin@example.com`) in the local environment, restart the backend, then enable push in Settings. On iOS, use the installed Home Screen web app. Supported browser push endpoints are restricted to known browser push services. Notifications are generic; online sessions receive realtime notifications, offline sessions may receive Web Push. Provider/device permissions and delivery are outside the application's control.

## Inbox navigation

The Chats view shows unarchived conversations and their real unread counts. Archive/unarchive is a local organization preference scoped to the signed-in account in this browser; it is not synchronized to other devices. Archived conversations still receive messages and remain archived until explicitly restored. Archiving does not delete messages, leave a group or change anyone else's access. The Contacts view lists existing direct conversation peers, including archived ones; start a new conversation to find other registered users.

## Group rules and history

| Action | Behavior |
|---|---|
| Create group | Creator is the sole owner; chosen users become members. Maximum 50 active members. |
| Add member | Owner or admin can add an account that has set up encryption. Duplicate active membership is rejected. The member sees the join event and future messages, not earlier messages or files. |
| Remove member | Owner may remove admins/members; admins may remove only regular members. The removed account loses server access to the group, history, attachments, receipt updates, replies and messages. All connected clients receive a targeted update. |
| Leave | Members/admins may leave freely. Owners must transfer ownership first or delete the group. |
| Rejoin | Creates a new visible-history boundary. No access to messages from previous membership periods via the server. |
| Roles | Only owner promotes/demotes admins or transfers ownership. Ownership transfer makes the former owner an admin. |
| Delete group | Only owner. Soft-deletes the group and revokes all memberships; no user can reopen it through the API. Database backups/retention can still contain ciphertext. |
| Delete account | Owner must transfer/delete owned groups first. Revokes account sessions, removes memberships and encrypted private-key backup, anonymizes account; other users retain messages/signature verification. Former direct chats are read-only. |
| Concurrent changes | PostgreSQL conversation row locks serialize membership mutations and message sends. Every recipient change increments a revision; stale encryption envelopes are rejected (409). |
| Edit after change | Disabled for messages created in a prior membership revision; this avoids re-encrypting old messages to a different audience. |

System messages document membership changes. Metadata (group names, memberships, timestamps, reply references, reactions, receipt state and sender identity) remains visible to the server.

**Important:** removing a member cannot erase messages/files they previously decrypted, downloaded, copied or captured. It prevents fetching via the server and excludes them from future encryption recipients. The rules are enforced server-side, not just hidden in the UI.

## Encryption design and limits

The client uses OpenPGP.js (not a custom RSA protocol) to generate/lock keys and encrypt each message to the current members, including the sender; messages are signed, checked against their chat/client/sender identity, and attachments are encrypted and bound by a signed digest. The server stores ciphertext and a passphrase-protected private-key backup. The encryption passphrase is **not** submitted to the server and should differ from the login password. Unlocking is local. Contact fingerprints are pinned on first use in the browser; compare fingerprints directly with contacts to verify identity. Lost passphrases are not recoverable. There is deliberately no silent key reset, rotation or escrow in this release.

This is an experimental self-hosted messenger, **not an audited Signal-equivalent**. OpenPGP encryption to static recipients does not provide forward secrecy, post-compromise security or automatic key transparency; a compromised device, modified served web client or unverified initial contact key can compromise confidentiality. Secure HTTPS deployment and independent security review are required before using this for sensitive communication. Existing plaintext messages imported from the previous version are marked as legacy and are not retroactively encrypted. No message content is included in push notifications. The app does not cache plaintext for offline use.

## Upgrade from the 2024 prototype

The database schema and API are incompatible with the old implementation by design. The Compose file uses a **new** PostgreSQL volume so it cannot silently upgrade or overwrite the old PostgreSQL 13 cluster. Do not mount the old PostgreSQL 13 data directory into PostgreSQL 17.

To preserve historical data:
1. Back up the old database and restore a logical dump to a new PostgreSQL server. Test with a disposable copy.
2. Point `DATABASE_URL` at the restored database. Run `alembic upgrade head` from `backend/` to create the new `chat_*` tables.
3. Run `python import_legacy.py` for a dry run. Verify the counts, then run `python import_legacy.py --apply` once. The importer refuses nonempty new tables, keeps the old tables untouched, imports the existing password hashes (upgrades bcrypt on login), groups, direct conversations and legacy messages, and assigns the earliest remaining member as owner. Historical membership start is respected. It does not import server-held RSA private keys, duplicate memberships, deleted-user/orphaned messages or old receipt state; all imported history is marked read.
4. Sign in with existing credentials and create new encryption keys. Every current member must set up keys before new messages can be sent. Review imported groups and names. The old tables/backups still contain historical sensitive data and require deliberate retention/disposal after verification.

## Development

Backend:
```sh
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
export COOKIE_SECURE=false
export APP_ORIGINS=http://localhost:5173
alembic upgrade head
uvicorn main:app --reload
```
SQLite is the default for **local development only**; configure PostgreSQL for real concurrency and production. API docs: http://localhost:8000/api/docs.

Frontend:
```sh
cd frontend
npm ci
npm run dev
```
Open http://localhost:5173. Vite proxies REST and WebSocket requests to the local backend.

## Verification

```sh
cd backend && python -m pytest -q --cov --cov-report=term-missing
cd ../frontend && npm ci && npm run build && npm run test:coverage
```

GitHub Actions runs the complete backend suite on SQLite and PostgreSQL, including PostgreSQL-only concurrency regressions, and validates Alembic migrations. Coverage is branch-aware and must be at least 90% for each backend run (excluding tests and Alembic migration scripts, which are exercised separately). The frontend unit suite measures API, cryptography, realtime and inbox navigation modules, requiring 90% statement/line/function and 80% branch coverage. UI components are not included in that unit coverage; the Docker/Chromium end-to-end job tests the real application. Backend JUnit/coverage XML and frontend HTML/JSON coverage reports are available as workflow artifacts.

The test suite covers authentication/session rotation and expiry, request guards, group role transitions and rejoin history, endpoint access matrices, stale revisions, duplicate sends, concurrency, pagination, receipts, attachment restrictions, edits/deletes/reactions, presence privacy, realtime revocation/isolation, push subscription ownership and mocked delivery, legacy import dry runs and rollback, signed OpenPGP payloads and recipients, tampering and reconnect behaviour.

To run the browser smoke test on a fresh instance, install Python Playwright, install Chromium with `python -m playwright install chromium`, then run `CHAT_URL=http://localhost:8080 python scripts/browser_smoke.py`. It registers disposable Alice, Bob and Charlie accounts, tests real encrypted group messages/edits/replies/reactions, file download and deletion, join/removal/rejoin, reload and key unlock, owner transfer/leave/delete, mobile direct chat and logout. Optional `SCREENSHOT_DIR` writes desktop/mobile smoke-test screenshots. To regenerate all of the README images, use a fresh test instance and run `CHAT_URL=http://localhost:8080 python scripts/capture_screenshots.py`. It creates disposable Alex, Sam and Mia accounts, uses the real browser and sends encrypted example conversations. Light appearance is the default; switch modes from the header or Settings. The browser test also checks archive persistence, contact navigation, dark-mode inversion, and responsive layouts. To run the PostgreSQL tests locally, set `CHAT_TEST_DATABASE_URL` to a **disposable** PostgreSQL database with a name ending in `_test`. The tests create and drop their application tables; never point them at your deployment database. Push provider calls are mocked; real device push and production deployment still require testing. Coverage does not establish protocol security or prove the absence of bugs.
