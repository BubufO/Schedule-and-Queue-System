# QueueSmart Backend

FastAPI backend for authentication, services, queues, notifications, and participation history.
Services, queues, the people in each queue (and their visit history), accounts, and
notifications are stored in a Supabase Postgres database. Sessions are still held in memory and
reset when the server restarts.

Run it with `uv run fastapi dev` (see `SETUP.md`). See the test commands below.
Full request and response details are at http://localhost:8000/docs while the server is running.

## Tests and coverage (Assignment 3)

From the repository root:

```bash
cd backend
uv sync --locked --group dev
uv run --locked python -m pytest --cov=app --cov-report=term-missing --cov-report=html --cov-report=xml
```

Alternatively, after installing `requirements.txt` into an activated Python 3.13+
environment, run the same `python -m pytest` command without `uv run --locked`.
No running API server, database, or environment secrets are required.

The suite contains direct unit tests and in-process API tests:

| File | Coverage focus |
| --- | --- |
| `tests/test_queueing.py` | Priority ordering, FIFO within a priority, unique tickets, wait estimates, visit lookup, history, seed data isolation |
| `tests/test_schemas.py` | Required fields, strict types, length/range boundaries, trimming, partial updates, leave identifiers |
| `tests/test_services_api.py` | Service lifecycle, duplicate names, ID collisions, validation error responses, deletion cancelling visits |
| `tests/test_queues_api.py` | Join/leave/serve/complete workflows, positions and waits, duplicate visits, manual reordering, history filtering, error responses |
| `tests/test_notifications.py` | Logged notification records, guest handling, close-to-front boundary, position changes, approaching-alert deduplication, tracking cleanup |
| `tests/test_notifications_api.py` | Queue event triggers, distinct approaching/turn alerts, user inbox filtering, mark-read, unread filtering, clearing, validation |
| `tests/test_history_api.py` | Served/left/removed/cancelled outcomes, active visits excluded, preserved visit details, user filtering, newest-first ordering across services |
| `tests/test_wait_times.py` | Duration boundaries, priority-aware join previews, isolation between services, live waits after leaving/serving/completing/reordering/removing and editing duration |
| `tests/test_auth.py` | Teammate-owned authentication and access-control suite, preserved unchanged from PR #10 |

Business tests get a fresh `Store(seed=False)`. API tests override the `get_store`
dependency and restore overrides afterwards, so tests do not alter the application's
shared store. Their `ScenarioClient` defaults to a fixture administrator session;
personal operations explicitly pass `client.headers_for(user_id)` for that user's
fixture session. Requests still exercise the real session/role/ownership checks;
no auth dependency is bypassed. Authentication tests keep their own seeded-store
and login fixtures. Seed data is tested separately. Tests check state changes as well as
HTTP responses, including that rejected requests leave state intact.

Coverage includes all code under `app`, with branch measurement enabled. Coverage
runs fail below 80%. Open `htmlcov/index.html` for the detailed report; `coverage.xml`
is available for tooling. These generated reports are ignored by Git and can be
regenerated for submission screenshots.

The `Backend tests` GitHub Actions workflow runs this command on pushes and pull
requests affecting the backend and uploads HTML/XML coverage as a
`backend-coverage` artifact. The results below were verified locally.

Verified after integrating `main` commit `bc32d47` (authentication PR #10):
**181 passed; 98.40% combined statement and branch coverage**, using Python 3.13.2.
This includes **138 business/validation tests** and the teammate's **43 existing
authentication tests**, which were not modified or duplicated. Services, queue
logic/endpoints, and notifications logic/endpoints each achieved 100% measured
statement and branch coverage. The shared store measured 96%; its default
global-store getter is bypassed by test dependency overrides.
This exceeds A3's 70–80% target. The installed
FastAPI/Starlette stack emits two dependency deprecation warnings; they do not fail
the tests.

Scope of this contribution: services, queues, notifications, wait-time estimation,
history, and their validation. Authentication and access-control testing remain
owned by the teammate's existing suite; profile settings remain outside this work.
To run only this contribution's tests, use `uv run --locked python -m pytest
--ignore=tests/test_auth.py` (without coverage flags). Run the full command above
for the team's aggregate coverage report. Coverage does not establish that all
assignment modules are complete. Tests use a temporary in-memory SQLite database
built from `app/models.py`, so they never touch Supabase.

## Layout

| Path | What it does |
| --- | --- |
| `app/main.py` | Creates the app, enables CORS, registers routers and error handlers |
| `app/database.py` | Connection to the Supabase database (`DATABASE_URL`) and the per-request session |
| `app/models.py` | Table models (`services`, `queues`, `queue_entries`, users), with the same constraints as the database |
| `app/store.py` | In-memory store for sessions, pending registrations and notifications |
| `app/schemas.py` | Request/response models and their validation rules |
| `app/errors.py` | Turns validation failures into clear 422 responses |
| `app/queueing.py` | Queue ordering and bookkeeping on the `queue_entries` table |
| `scripts/create_queue_entries.py` | Creates `queue_entries` in Supabase; `--seed-visitors` adds demo visitors |
| `app/wait_estimates.py` | Wait-time estimates that learn from each service's past visits |
| `scripts/seed_visit_history.py` | Adds past served/left visits to `queue_entries` so estimates have history |
| `app/security.py` | Password hashing, session tokens, and the `require_user` / `require_admin` checks |
| `app/routers/auth.py` | Authentication endpoints |
| `app/routers/services.py` | Service Management endpoints |
| `app/routers/queues.py` | Queue Management endpoints |
| `app/notifications.py` | Notification triggers, position tracking, approaching-alert deduplication |
| `app/routers/notifications.py` | List, mark read, and clear user notifications |
| `app/invites.py` | Invite tokens and link lookup |
| `app/routers/invites.py` | Create, preview and redeem one-time invite links |

## Database

1. Copy `backend/.env.example` to `backend/.env`.
2. In Supabase, open your project, click **Connect**, and copy the **Session pooler** connection
   string. Paste it as `DATABASE_URL` and replace `[YOUR-PASSWORD]` with your database password.
   The pooler works on any network; the direct connection needs IPv6.
3. Start the backend and open http://localhost:8000/health/db. It should say
   `{"database": "connected"}`.

`.env` is git-ignored, so the password is never committed. Without it, or if Supabase can't be
reached, database endpoints return 503 with a message saying what to fix.

| Table | Used for |
| --- | --- |
| `services` | Every service. Create, update, list and delete read and write this table. |
| `queues` | One row per service: its open/closed status and created date. Opening or closing a queue updates `queues.status` and keeps `services.is_open` matching. A new service gets a queue row, and deleting a service deletes it. |
| `queue_entries` | One row per visit. A visit is `waiting` (with a `position`, 1 = next), then `serving`, then ends as `served`, `left`, `removed` or `cancelled` with `ended_at` set; finished rows are the visit history. Each row keeps its service's id and name, so deleting a service cancels its visits but keeps them in history (`queue_id` becomes NULL). Partial unique indexes allow one active visit per user and one person being served per queue. |
| `notifications` | Each user's inbox, newest first by `created_at`. Joining, leaving, being removed or served, and position changes add rows with `status` `sent`; mark-read sets `status` to `viewed` and fills `viewed_at`, and clearing deletes the user's rows. Only users with an account get rows; deleting an account deletes its notifications, and deleting a service sets their `service_id` to NULL. |

`queue_entries` is created from the model with `python scripts/create_queue_entries.py`
(run once; safe to repeat). Add `--seed-visitors` to insert the demo visitors into an empty table.

## Authentication and roles

Sign in with `POST /auth/login` (or finish registering with `POST /auth/verify`) to get a token,
then send it on every request as `Authorization: Bearer <token>`. Sessions last 12 hours and end
on logout or a server restart.

There are two roles. **Clients** (`client`) join and leave queues and see their own history and
notifications. **Administrators** (`admin`) manage services and run queues. Self-registration
always creates a client; administrator accounts are seeded. The "Who" column below is enforced:

| Who | Needs |
| --- | --- |
| Public | Nothing |
| User | A session for the account named by `userId` (guests acting by `entryId` need none) |
| Admin | An administrator session |

Requests without a valid token get 401; a signed-in user without the right role, or acting for
another account, gets 403.

Seed accounts: `admin` / `password` (administrator) and `user` / `password` (client).

Passwords are hashed with salted PBKDF2-SHA256 and never stored or returned in plain text.
There is no email or SMS provider yet: every verification code is `123456`, and it is written to
the server log instead of being sent.

## Endpoints

### Authentication

| Method | Path | Who | Description |
| --- | --- | --- | --- |
| POST | `/auth/register` | Public | Start registering a client. Body: `displayName`, `username`, `password`, `email`, optional `phone` and `channel` (`email` or `sms`). Returns a verification challenge |
| POST | `/auth/verify` | Public | Confirm the code. Body: `verificationId`, `code`. Activates the account and returns a session |
| POST | `/auth/verify/resend` | Public | Send a new code (30s cooldown), optionally by another `channel` |
| POST | `/auth/login` | Public | Body: `username`, `password`. Returns `{token, expiresAt, account}` |
| GET | `/auth/me` | User | The signed-in account |
| POST | `/auth/logout` | User | End this session |

A code is good for 10 minutes and 5 tries. A pending registration holds its username and email
until it is verified or expires.

### Service Management

| Method | Path | Who | Description |
| --- | --- | --- | --- |
| GET | `/services` | Public | List all services |
| GET | `/services/{id}` | Public | Get one service |
| POST | `/services` | Admin | Create a service (starts closed) |
| PATCH | `/services/{id}` | Admin | Update any of a service's fields, including opening or closing its queue |
| DELETE | `/services/{id}` | Admin | Delete a service and cancel its queue |

### Queue Management

| Method | Path | Who | Description |
| --- | --- | --- | --- |
| POST | `/queues/{id}/join` | User or admin | Join a queue. Body: `name`, optional `userId` and `priority`. Without `userId` (a walk-in), an admin session is required; guests join with an invite |
| POST | `/queues/{id}/leave` | User or guest | Leave a queue. Body: `userId`, or `entryId` for guests |
| GET | `/queues/{id}` | Public | View a queue: who is waiting, positions, wait times, who is being served |
| POST | `/queues/{id}/serve-next` | Admin | Finish the current visit and call the next person |
| POST | `/queues/{id}/complete` | Admin | Finish the current visit without calling anyone |
| DELETE | `/queues/{id}/entries/{entryId}` | Admin | Remove someone from the queue |
| POST | `/queues/{id}/entries/{entryId}/move` | Admin | Move someone up or down one place |
| GET | `/queues` | Public | Every service's queue at once |
| GET | `/queues/history?userId=` | User | A user's finished visits, newest first |

### Invites (one-time join links)

| Method | Path | Who | Description |
| --- | --- | --- | --- |
| POST | `/queues/{id}/invites` | Admin | Create a one-time link to join the queue. Returns `{id, serviceId, token, expiresAt}` |
| GET | `/invites/{token}` | Public | What the link is for: service, open/closed, estimated wait, expiry |
| POST | `/invites/{token}/redeem` | Public | Join with the link. Signed-in clients join as themselves; otherwise body `name` is required and they join as a guest |

How it works:

- Staff press **Create link** on the Queue Management screen and copy the link
  (`<web app>/join/<token>`) to share however they like. The frontend builds the URL from
  `EXPO_PUBLIC_WEB_URL`, or the web page's own address.
- A link works **once**, for **whoever opens it**, within **24 hours**. Opening it shows a
  confirm screen; the invite is used up only when the visitor presses Join, so link previews
  can't use it up. If the join fails (queue closed, already in a queue), it stays usable.
- Only a SHA-256 hash of the token is stored (`join_invites` table), so the token is returned
  only when the link is created. Deleting a service deletes its invites.
- Joining without an account requires an invite: `POST /queues/{id}/join` without a `userId`
  needs an administrator session (staff adding a walk-in).
- Errors: 404 unknown link or service, 409 queue closed, 410 link used or expired.

Setup: apply `sql/002_join_invites.sql` once in the Supabase SQL editor.

### Notifications

| Method | Path | Who | Description |
| --- | --- | --- | --- |
| GET | `/notifications?userId=` | User | A user's notifications, newest first (`unreadOnly=true` to filter) |
| POST | `/notifications/{id}/read` | User | Mark one of your notifications read |
| DELETE | `/notifications?userId=` | User | Clear a user's notifications |

Queue changes trigger joined, left, removed, position-update, approaching, and turn
notifications. Approaching means position 1 or 2, once per visit. Notifications are
stored in memory and logged; no email or SMS service is required.

**Queue ordering:** people are served by priority first (high, then medium, then low), and in
arrival order within the same priority.

### Administrator reports

Open **Admin → Reports**, choose an optional service and date range, and select
**Generate report**. The date range includes both endpoints and matches the date
a visit joined the queue in UTC. **Download CSV** on the web exports the latest
database results for the applied filters. The native app can share the CSV as text.

| Method | Path | Who | Description |
| --- | --- | --- | --- |
| GET | `/reports/queue-activity` | Admin | Preview queue usage, per-service activity, registered customers, and individual visits |
| GET | `/reports/queue-activity.csv` | Admin | Download the same report as a UTF-8 CSV file |

Both endpoints accept optional `serviceId`, `startDate`, and `endDate` query
parameters. Send dates as `YYYY-MM-DD` and authenticate with an administrator's
bearer token. Reporting reads the existing services, queues, customer accounts
and queue entries. It needs no additional database tables.

The report counts visits by their current status. Average wait is the time from
joining to starting service for completed visits with a recorded start time. A
blank CSV value means there were no measured waits. Guest visits appear in the
visit history with a blank user ID. An unfiltered report also lists registered
customers who have never joined a queue. Saved visit history remains reportable
after its service is deleted.

The [sample CSV](../docs/examples/queuesmart-queue-report.csv) was downloaded
from the report endpoint using a temporary PostgreSQL database populated through
the normal queue APIs with fictional visitors. It covers December 3, 2026 UTC.
It shows two completed Academic Advising visits (5 and 4 minutes of wait) and
one visitor waiting for IT Help Desk. The overall average is 4.5 minutes.

For the reporting part of the live demo:

1. As a client, join an open service. As an administrator, call the client from
   **Queues** and complete the visit.
2. Open **Reports** as the administrator, select the service, and generate the
   report. Find the visit under **Queue participation** and point out the served
   count and measured average wait.
3. Download the CSV and open it to show the summary, service, customer, and
   visit rows. If demonstrating persistence after a backend restart, sign in
   again and generate the report with the same filters.

## Wait-time estimation

The backend estimates the minutes until a visitor is called. The starting point is the basic
formula:

```text
wait = configured duration × (waiting people ahead + 1 if someone is being served)
```

`app/wait_estimates.py` improves it with each service's history in `queue_entries`, using
three simple rules:

1. **Real visit length.** The median of the service's recent served visits
   (`ended_at - started_at`; last 30 days, newest 50), blended with the configured
   duration, which counts as 5 visits' worth of evidence. Visits longer than 4 times the
   configured duration (for example, staff forgetting to press Complete) are ignored.
2. **Time already spent.** The person being served only adds the time they likely have
   left (the learned length minus time elapsed, at least 10% of a visit), not a full visit.
3. **People who leave.** If a share of a service's line usually leaves before being
   served, the people ahead count for a little less. The share is pulled toward zero for
   small samples and capped at 50%.

```text
wait = people ahead × (1 − leave rate) × learned visit length + time left for the current visit
```

Each rule only switches on once a service has at least 5 finished visits in the window.
Until then the estimate is exactly the basic formula, so a new service behaves as before.
Estimates are rounded up to whole minutes.

For example, the IT Help Desk is set to 10 minutes, but its recent visits take about 14. With
8 people waiting, the basic formula says 80 minutes; the history-based estimate says 96.

Queue responses include what the estimate is based on: `averageVisitMinutes` (the learned
visit length), `estimateBasis` (`history` or `configured`) and `historyVisits` (how many
recent served visits it was learned from). `estimatedWaitMinutes` is the preview for a
default medium-priority arrival, and each waiting entry returns its own
`estimatedWaitMinutes` for its position. The join screen, admin overview and queue screens
show these values with a "Based on N recent visits" line.

To give your database history to learn from, run from the `backend` folder:

```bash
python scripts/seed_visit_history.py --dry-run   # preview
python scripts/seed_visit_history.py             # add about two weeks of past visits
```

It adds finished visits (served with `started_at`/`ended_at`, plus some who left) for every
service, each with its own realistic pace. Services that already have enough recent history
are skipped, so it is safe to run more than once.

`app/queueing.py` still has the basic formula as `wait_minutes` and `join_wait_minutes`.

## Validation

Every request body is checked before it reaches the endpoint code:

| Field | Rules |
| --- | --- |
| Service `name` | Required, text, 1 to 100 characters, unique (ignoring case) |
| Service `description` | Required, text, 1 to 500 characters |
| `durationMinutes` | Required, whole number, 1 to 480 |
| `priority` | `low`, `medium` or `high` (defaults to `medium`) |
| `isOpen` | `true` or `false` (update only) |
| Visitor `name` | Required, text, 1 to 60 characters |
| `userId` / `entryId` | Text, 1 to 64 characters |
| `displayName` | Required, text, 1 to 60 characters |
| `username` | Required, 3 to 32 letters, numbers, dots, dashes or underscores; unique, ignoring case |
| `password` | Required, 8 to 128 characters with at least one letter and one number (login only checks it is present) |
| `email` | Required, a valid address, at most 254 characters; unique, ignoring case |
| `phone` | Optional, 10 to 15 digits after removing spaces and punctuation; required when `channel` is `sms` |
| `code` | Exactly 6 digits |

Self-registration cannot set `role`: it is an unknown field and is rejected.

Text is trimmed first (except passwords), so a name of only spaces counts as missing. Unknown fields are rejected.

Error responses:

| Status | When | Body |
| --- | --- | --- |
| 422 | Missing fields, wrong types, values out of range | `{"detail": "Some fields are invalid.", "errors": [{"field": "name", "message": "Must be at most 100 characters."}]}` |
| 400 | Wrong verification code (says how many tries are left) | `{"detail": "That code is incorrect. 4 attempts left."}` |
| 401 | Missing or expired token, or wrong username or password | `{"detail": "Incorrect username or password."}` |
| 403 | Signed in, but without the role or the account the request needs | `{"detail": "Administrator access required."}` |
| 404 | Unknown service, queue entry, or verification | `{"detail": "Service \"x\" was not found."}` |
| 410 / 429 | Verification code expired / too many tries or resent too soon | `{"detail": "This code has expired. Send a new one."}` |
| 409 | Request conflicts with the current state (queue closed, already in a queue, duplicate name, username or email taken, nobody waiting) | `{"detail": "This service is currently closed."}` |

## A4: credentials and profiles

Apply `sql/001_users.sql` once in the Supabase SQL editor before using authentication.
It creates `user_credentials` and `user_profiles` without modifying services/queues.
The two tables share a string user ID (up to 64 characters), which other tables can
reference as `user_credentials.id`. Email is stored once on credentials; a profile
references that email's owner through its user ID. Roles remain `client` (User)
and `admin` (Administrator) for compatibility with the existing UI.

Verified registrations write credentials and profile in one transaction, using
random UUID-based IDs that stay unique across restarts. Username and email have
case-insensitive unique database indexes. Passwords use the existing salted PBKDF2
hash format; password hashes are never included in API responses. Profile edits,
notification preferences, and password changes are persisted too. Self-registration
cannot choose an administrator role.

Sessions and pending verification challenges remain in memory: after restarting,
users sign in again and unfinished registrations must restart. Accounts survive.
The in-memory demo accounts are not automatically copied to the database. Register
an account normally; a database administrator can grant its `user_credentials` row
the `admin` role explicitly. Queue entries/history/notifications remain separate
team-owned persistence work.

Tests use isolated SQLite databases and never contact Supabase. Run:

```sh
uv sync --locked --group dev
uv run --locked python -m pytest --cov=app --cov-report=term-missing --cov-report=html --cov-report=xml
```
