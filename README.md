# pulse-api

The REST API of **Pulse**, a blogging platform, on top of the `pulse_blog`
PostgreSQL database from Week 7. Built in Week 8 with FastAPI, SQLAlchemy 2.0
(async, with asyncpg) and Alembic. Week 9 added authentication and
authorization: passwords hashed with bcrypt, login with the OAuth2 password
flow, JWT access and refresh tokens, roles and ownership. Week 10 made it a
production-shaped API: one versioned router, real-time notifications over a
WebSocket, background tasks, post images (upload and download), a streaming CSV
export, startup checks in `lifespan`, and middleware for rate limiting, request
tracing and unhandled errors.

## Stack

- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- FastAPI
- SQLAlchemy 2.0 with `AsyncSession` and the `asyncpg` driver
- Alembic for migrations
- pydantic-settings (configuration from `.env`)
- pwdlib with bcrypt (password hashing)
- PyJWT (JSON Web Tokens, HS256)
- WebSockets (`websockets`, through `uvicorn[standard]`) and `BackgroundTasks`
- aiofiles (async file writes) and python-multipart (file uploads)
- PostgreSQL 17 (16 or newer works)

## Setup

1. Have the Week 7 database ready. From the `pulse-blog-db/` folder next to this
   repository (the three Week 7 SQL files):

   ```bash
   dropdb --if-exists pulse_blog && createdb pulse_blog && \
   psql -v ON_ERROR_STOP=1 -d pulse_blog -f 01-schema.sql -f 02-seed.sql -f 04-indexes.sql
   ```

2. Install the dependencies (from this folder):

   ```bash
   uv sync
   ```

3. Create your `.env` from the example and fill it in:

   ```bash
   cp .env.example .env
   uv run python -c "import secrets; print(secrets.token_urlsafe(32))"   # your JWT_SECRET_KEY
   ```

   `.env` holds secrets and is git-ignored; `.env.example` is committed. Run
   every command from this folder: the app reads `.env` from the current
   directory. An exported environment variable wins over `.env` (`unset
   DATABASE_URL` if you still export it from Week 8).

4. Bring the schema to the latest migration:

   ```bash
   uv run alembic upgrade head
   ```

## Development users

The migration that adds `users.hashed_password` gives the 12 seed users the
same **development-only** password: `pulse-dev-2026`. It is there so you can
log in as each role; never use seed passwords outside your machine.

| Username | Role | Notes |
|---|---|---|
| `ana_garcia` | admin | |
| `ben_carter` | editor | author of post 1 and of draft 28 |
| `chloe_kim` | editor | |
| `kai_tanaka` | user | author of comment 1 |
| `lena_novak` | user | inactive: login answers 403 |

## Run

```bash
uv run uvicorn app.main:app
```

At startup the app checks the database (`SELECT version()`) and creates the
`var/` folders (uploads, outbox, analytics); if PostgreSQL is not reachable it
does not start. `--reload` works too, but it restarts the app (and drops every
WebSocket) on each save.

- API docs: http://localhost:8000/docs (use **Authorize** to log in)
- Health check: http://localhost:8000/ (database, pool, uptime and open WebSockets)
- WebSocket test page: http://localhost:8000/api/v1/ws/client
- `DB_ECHO=1 uv run uvicorn app.main:app` prints every SQL statement.

Log in from the terminal (the token endpoint takes form data, not JSON):

```bash
curl -s -X POST http://localhost:8000/api/v1/auth/token \
  -d 'username=chloe_kim&password=pulse-dev-2026'
```

Listen to someone's notifications from the terminal, then comment on one of
their posts from another terminal (post 1 is `ben_carter`'s):

```bash
uv run python -m scripts.ws_listen ben_carter
```

The full tour and the access matrix send dozens of requests in a few seconds,
so start the server with higher limits for them:

```bash
RATE_LIMIT_PER_MINUTE=1000 LOGIN_RATE_LIMIT_PER_MINUTE=1000 uv run uvicorn app.main:app
```

Full tour of the API against the running server (it creates its own data,
deletes it at the end and closes the sessions it opened):

```bash
uv run python -m scripts.walkthrough
```

Who can do what, per role, without changing any data:

```bash
uv run python -m scripts.access_matrix
```

Every HTTP route, one per line (from the OpenAPI schema):

```bash
uv run python -m scripts.list_routes
```

## Configuration

Besides `DATABASE_URL` and `JWT_SECRET_KEY`, every setting has a default in
`app/config.py` and can be changed in `.env` or the environment:

| Variable | Default | What it does |
|---|---|---|
| `APP_ENV` | `development` | `production` hides the exception type and message in 500 responses |
| `RATE_LIMIT_PER_MINUTE` | `30` | Requests per minute per IP, all routes |
| `LOGIN_RATE_LIMIT_PER_MINUTE` | `5` | Requests per minute per IP to `POST /api/v1/auth/token` |
| `EMAIL_DELAY_SECONDS` | `2.0` | How long the simulated email takes |
| `OUTBOX_PATH` | `var/outbox.log` | Where the simulated emails are written |
| `ANALYTICS_PATH` | `var/analytics.log` | One JSON line per analytics event |
| `UPLOAD_DIR` | `var/uploads` | Post images |
| `MAX_IMAGE_BYTES` | `5242880` | 5 MB |

## Authentication

- `POST /api/v1/auth/token` (OAuth2 password flow, form data) returns an
  **access token** (15 minutes) and a **refresh token** (7 days).
- Send the access token on every protected request:
  `Authorization: Bearer <access_token>`.
- `POST /api/v1/auth/refresh` exchanges a refresh token for a new pair. Each
  refresh token works **once** (rotation). Reusing a spent one revokes every
  session of that user.
- `POST /api/v1/auth/logout` revokes a refresh token. The access token keeps
  working until it expires: a JWT cannot be switched off without checking a
  list on every request.

Access token claims: `sub` (user id, as a string), `role`, `type`
(`access`), `iat`, `exp`. Refresh tokens also carry a `jti`, the id stored in
the `refresh_tokens` table. The role in the token is informative: permissions
are checked against the user loaded from the database on every request, so a
deactivated account or a role change applies on the next request.

## Endpoints

Auth column: **public** (no token), **optional** (works without a token and
shows more with one), **user** (any active user), **editor+** (editor or
admin), **admin**, **owner** (the author or an admin).

| Method | Path | Auth | Description | Errors |
|---|---|---|---|---|
| GET | `/` | public | Health check: database, pool, uptime, open WebSockets | |
| POST | `/api/v1/auth/register` | public | Create an account (role `user`) | 409, 422 |
| POST | `/api/v1/auth/token` | public | Log in: access and refresh tokens | 401, 403 inactive, 422 |
| POST | `/api/v1/auth/refresh` | public | New token pair from a refresh token | 401, 403 |
| POST | `/api/v1/auth/logout` | public | Revoke a refresh token | 401 |
| GET | `/api/v1/auth/me` | user | The user of the token | 401, 403 |
| GET | `/api/v1/users` | admin | List users (`skip`, `limit`) | 401, 403, 422 |
| GET | `/api/v1/users/{user_id}` | admin | Get a user | 401, 403, 404 |
| POST | `/api/v1/users` | admin | Create a user with any role | 401, 403, 409, 422 |
| PUT | `/api/v1/users/{user_id}` | admin | Partial update: `email`, `role`, `is_active` | 401, 403, 404, 409, 422 |
| DELETE | `/api/v1/users/{user_id}` | admin | Delete a user without posts | 401, 403, 404, 409 in use |
| GET | `/api/v1/categories` | public | List categories with their `post_count` | |
| GET | `/api/v1/categories/{category_id}` | public | Get a category | 404 |
| POST | `/api/v1/categories` | admin | Create a category | 401, 403, 409, 422 |
| DELETE | `/api/v1/categories/{category_id}` | admin | Delete a category; its posts stay, without category | 401, 403, 404 |
| GET | `/api/v1/posts/export` | optional | CSV of the posts you can see, streamed (`Content-Disposition: attachment`) | 401 |
| GET | `/api/v1/posts` | optional | Page of posts: published, plus your drafts (all for admin) | 401, 422 |
| GET | `/api/v1/posts/{post_id}` | optional | Get a post; someone else's draft is a 404 | 401, 404 |
| POST | `/api/v1/posts` | editor+ | Create a post; the author is the token's user | 401, 403, 404, 409, 422 |
| PUT | `/api/v1/posts/{post_id}` | owner | Partial update | 401, 403, 404, 409, 422 |
| DELETE | `/api/v1/posts/{post_id}` | owner | Delete a post with its comments, tags and image | 401, 403, 404 |
| POST | `/api/v1/posts/{post_id}/image` | owner | Upload (or replace) the post image: multipart field `file`, JPEG or PNG, up to 5 MB | 401, 403, 404, 413, 415 |
| GET | `/api/v1/posts/{post_id}/image` | optional | The post image (`image/png` or `image/jpeg`) | 401, 404 |
| GET | `/api/v1/posts/{post_id}/comments` | optional | Comments of a post you can see | 401, 404 |
| POST | `/api/v1/posts/{post_id}/comments` | user | Comment on a post; the post author gets a notification (WebSocket + email) | 401, 403, 404, 422 |
| PUT | `/api/v1/comments/{comment_id}` | owner | Edit a comment | 401, 403, 404, 422 |
| DELETE | `/api/v1/comments/{comment_id}` | owner | Delete a comment | 401, 403, 404 |
| GET | `/api/v1/notifications` | user | Your notifications, newest first (`unread_only`, `skip`, `limit`), with `total` and `unread` | 401, 422 |
| PUT | `/api/v1/notifications/{notification_id}/read` | user | Mark one of yours as read (someone else's is a 404) | 401, 404 |
| WS | `/api/v1/ws/notifications?token=<access token>` | user | Real-time notifications. First message: `{"type": "connected", "user": ..., "unread": n}`; then `{"type": "notification", "data": {...}}`. Send `ping`, get `{"type": "pong"}` | handshake 403 |

Every response carries `X-Request-ID` (send your own to trace a request) and
`X-Process-Time`. Responses that passed the rate limiter carry
`X-RateLimit-Limit` and `X-RateLimit-Remaining`.

## Background tasks

They run after the response is sent, in the same process:

| When | Task | Where to see it |
|---|---|---|
| Someone comments on your post | `push_notification`: the notification over your WebSockets | `scripts.ws_listen`, the test page |
| Someone comments on your post | `send_comment_email`: a simulated email (waits `EMAIL_DELAY_SECONDS`) | `var/outbox.log` |
| Someone registers | `log_event("user_registered")` | `var/analytics.log` |

Each task opens its own database session and logs its own errors: the client
already has its response. They are not persistent: a restart loses the pending
ones (a task queue such as Celery or RQ solves that).

Business errors share one format:

```json
{"detail": "El post 99 no existe", "error_code": "NOT_FOUND", "status_code": 404}
```

| `error_code` | Status | When |
|---|---|---|
| `UNAUTHORIZED` | 401 | No token, invalid or expired token, wrong username or password, spent refresh token. Comes with `WWW-Authenticate: Bearer` |
| `FORBIDDEN` | 403 | Inactive account, a role that is not enough, or a resource that is not yours |
| `NOT_FOUND` | 404 | The resource does not exist (or is a draft you cannot see) |
| `DUPLICATE` | 409 | A unique value that is already taken |
| `IN_USE` | 409 | A user with posts cannot be deleted |
| `FILE_TOO_LARGE` | 413 | An image over 5 MB |
| `UNSUPPORTED_MEDIA_TYPE` | 415 | Not JPEG or PNG, or the bytes don't match the declared type |
| `RATE_LIMITED` | 429 | Too many requests from your IP. Comes with `Retry-After` |
| `INTERNAL_ERROR` | 500 | An unhandled error. Comes with `request_id`; in development, also `debug` |

401 means "we don't know who you are"; 403 means "we know, and you can't".

## Project structure

```
pulse-api/
├── .env.example               # the variables the app needs (copy it to .env)
├── alembic.ini
├── migrations/
│   ├── env.py                 # reads the settings, target_metadata = Base.metadata
│   └── versions/              # the six revisions (see Migrations)
├── app/
│   ├── main.py                # app, lifespan, middleware (in order), error handler, health check
│   ├── api.py                 # api_router: every router under /api/v1
│   ├── config.py              # Settings with pydantic-settings: .env and environment
│   ├── database.py            # engine (one per app), async_session_factory, get_db
│   ├── security.py            # bcrypt (pwdlib) and JWT (PyJWT)
│   ├── permissions.py         # who can see a post, owner-or-admin rule
│   ├── exceptions.py          # PulseError and its subclasses
│   ├── realtime.py            # ConnectionManager: open WebSockets per user
│   ├── tasks.py               # background tasks: push, email, analytics
│   ├── storage.py             # post images on disk: validate, save, delete
│   ├── dependencies.py        # services per request, get_current_user, require_role
│   ├── models/                # SQLAlchemy models (Week 7 schema + auth columns and tables)
│   ├── schemas/               # Pydantic: what comes in and what goes out
│   ├── repositories/          # SQL only: one repository per model, no commit
│   ├── services/              # business rules and the commit
│   ├── routers/               # HTTP only, plus the WebSocket (ws.py)
│   ├── static/                # ws_client.html, the WebSocket test page
│   └── middleware/            # tracing (X-Request-ID), errors, rate limiting
├── scripts/                   # walkthrough, access_matrix, list_routes, ws_listen
└── var/                       # git-ignored: uploads/, outbox.log, analytics.log
```

## Migrations

| Revision | What it does |
|---|---|
| `3c8f2a91d0b4` baseline | Nothing: the tables were created by the Week 7 SQL files |
| `9e41b7c2a5d6` add updated_at to comments | `comments.updated_at TIMESTAMPTZ NOT NULL DEFAULT now()`, filled with `created_at` |
| `4b7d9e2f1a63` add hashed_password to users | Nullable column, backfill with the development password hash, then `NOT NULL` |
| `c5e8a1f3b7d2` add refresh_tokens table | `refresh_tokens` (`jti` unique, `user_id` with `ON DELETE CASCADE`, `expires_at`, `revoked_at`) |
| `d4a7e1c9b2f5` add notifications table | `notifications` (recipient, actor, post, comment, `kind`, `read_at`), every FK with `ON DELETE CASCADE` |
| `e8b3f6a2c9d1` add image_filename to posts | `posts.image_filename VARCHAR(64)`, nullable: existing posts have no image |

```bash
uv run alembic current          # where the database is
uv run alembic history          # every revision
uv run alembic check            # are the models and the database in sync?
uv run alembic downgrade -1     # undo the last migration
```

Every autogenerated migration is reviewed before `upgrade`: the one for
`hashed_password` came out as a plain `NOT NULL` column, which fails on a table
that already has rows.

## Design decisions

Week 10:

- **One versioned router.** Each router has its own prefix (`/posts`); `/api/v1`
  is set once, in `app/api.py`. A `v2` would be a second router.
- **Notifications are stored, then pushed.** The comment and its notification
  are inserted in the same transaction. The WebSocket push is a best effort:
  whoever was offline reads them later with `GET /api/v1/notifications`.
- **The WebSocket authenticates before `accept()`**, with the access token in
  the query string (browsers can't set headers on a WebSocket). It opens its own
  short session instead of `Depends(get_db)`, so an open socket doesn't hold a
  database connection for hours. Tokens in URLs end up in access logs: use
  `wss://` and short-lived tokens in production.
- **Slow work goes to background tasks**, which receive ids (never the
  request's session) and catch their own errors.
- **Images are validated by their bytes**, not only by the declared type, are
  saved under a new random name (never the client's), and are size-checked
  while being written, chunk by chunk.
- **The CSV export is streamed** from a server-side cursor: memory stays flat
  whatever the number of posts. `/posts/export` is declared before
  `/posts/{post_id}`, or it would be a 422.
- **Fail fast at startup**: no database, no app.
- **Middleware order matters.** The last one registered is the outermost:
  CORS (outermost), tracing, errors, rate limiting (innermost). So a 429 or a
  500 still carries CORS headers and `X-Request-ID`, and is logged.
- **Rate limits and the WebSocket manager live in memory**, per process: with
  several workers or servers each one counts on its own. Week 11 moves them to
  Redis.

Week 9:

- **Configuration lives in `.env`**, read by pydantic-settings. Required
  values have no default, so a missing `DATABASE_URL` or `JWT_SECRET_KEY` stops
  the app at startup. The JWT key must be at least 32 characters.
- **bcrypt through pwdlib**, cost 12. passlib is unmaintained and breaks with
  current bcrypt releases. Hashing runs in a thread (`asyncio.to_thread`) so a
  login doesn't freeze the event loop. Passwords are limited to 72 bytes (the
  bcrypt limit; bytes, not characters): registering a longer one is a 422, and
  logging in with one is the same 401 as a wrong password, never a 500.
- **The password never leaves the API.** Only the hash is stored, and every
  route has a `response_model` without `hashed_password`.
- **Same answer for unknown user and wrong password** (401, same message, same
  time: an unknown username is checked against a dummy hash).
- **Short access tokens, rotating refresh tokens.** Access tokens are not
  stored; refresh tokens are stored by `jti` and revoked on use, on logout and
  on reuse. Revocation is one atomic `UPDATE ... WHERE revoked_at IS NULL`, so
  two concurrent refreshes with the same token cannot both succeed.
- **The author comes from the token**, never from the body: `PostCreate` and
  `CommentCreate` have no `author_id` or `user_id` (`extra="forbid"` turns one
  into a 422).
- **Roles in dependencies, ownership in services.** `require_role(...)` runs
  before the body is validated; the owner check needs the resource, so it runs
  in the service, after a 404 check.
- **Drafts are private.** Anonymous readers see published posts; authors also
  see their drafts; admins see everything. Someone else's draft is a 404, not a
  403, so the answer doesn't confirm it exists.
- **The Week 8 decisions still hold:** models mirror the Week 7 schema, the
  service commits (not `get_db`), unique violations become 409 by constraint
  name, deletes are done by PostgreSQL (`passive_deletes=True`), and a user
  with posts cannot be deleted (409).

## Not implemented yet

A shared rate limiter and WebSocket fan-out across processes (Redis, Week 11),
a persistent task queue for emails, a real email provider, image resizing, a
scheduled cleanup of expired refresh tokens, and revoking an access token
before it expires.
