# pulse-api

The REST API of **Pulse**, a blogging platform, on top of the `pulse_blog`
PostgreSQL database from Week 7. Built in Week 8 with FastAPI, SQLAlchemy 2.0
(async, with asyncpg) and Alembic. Week 9 added authentication and
authorization: passwords hashed with bcrypt, login with the OAuth2 password
flow, JWT access and refresh tokens, roles and ownership. Week 10 made it a
production-shaped API: one versioned router, real-time notifications over a
WebSocket, background tasks, post images (upload and download), a streaming CSV
export, startup checks in `lifespan`, and middleware for request tracing and
unhandled errors. Week 11 moves the parts that used to live in one process into
**Redis**: a read-through cache with explicit invalidation, rate limiting shared
by every worker, notification fan-out over pub/sub, and an autosave scratchpad
for the editor. The API still works when Redis is down: it is slower and loses
the live extras, not the data.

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
- redis-py (`redis.asyncio`): cache, counters, pub/sub and the autosave
- PostgreSQL 17 (16 or newer works) and Redis 7

## Setup

1. Have the Week 7 database ready. From the `pulse-blog-db/` folder next to this
   repository (the three Week 7 SQL files):

   ```bash
   dropdb --if-exists pulse_blog && createdb pulse_blog && \
   psql -v ON_ERROR_STOP=1 -d pulse_blog -f 01-schema.sql -f 02-seed.sql -f 04-indexes.sql
   ```

2. Start Redis (a throwaway container on the default port is enough):

   ```bash
   docker run -d --name pulse-redis -p 6379:6379 redis:7-alpine
   ```

3. Install the dependencies (from this folder):

   ```bash
   uv sync
   ```

4. Create your `.env` from the example and fill it in:

   ```bash
   cp .env.example .env
   uv run python -c "import secrets; print(secrets.token_urlsafe(32))"   # your JWT_SECRET_KEY
   ```

   `.env` holds secrets and is git-ignored; `.env.example` is committed. Run
   every command from this folder: the app reads `.env` from the current
   directory. An exported environment variable wins over `.env` (`unset
   DATABASE_URL` if you still export it from Week 8).

5. Bring the schema to the latest migration (Week 11 adds no table):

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
# several workers: the notification fan-out over Redis is what makes this work
uv run uvicorn app.main:app --workers 2
```

At startup the app checks the database (`SELECT version()`) and creates the
`var/` folders (uploads, outbox, analytics); if PostgreSQL is not reachable it
does not start. Redis is checked too, but it is optional: if it does not answer,
the app starts anyway and the health check says `degraded`. `--reload` works
too, but it restarts the app (and drops every WebSocket) on each save.

- API docs: http://localhost:8000/docs (use **Authorize** to log in)
- Health check: http://localhost:8000/ (database, Redis, pool, uptime, open WebSockets)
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

Full tour of the API against the running server (**72 steps**: it also checks
`X-Cache`, the invalidation of posts and users, the autosave and, when Redis is
down, the degraded `503`; it creates its own data, deletes it at the end and
closes the sessions it opened):

```bash
uv run python -m scripts.walkthrough
```

See the Redis side without reading the code (posts cached, an autosave, the
keys and their TTLs):

```bash
uv run python -m scripts.redis_tour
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
| `RATE_LIMIT_PER_MINUTE` | `30` | Requests per minute, per valid user or per IP, all routes |
| `LOGIN_RATE_LIMIT_PER_MINUTE` | `5` | Login attempts per minute per IP (sliding window) |
| `EMAIL_DELAY_SECONDS` | `2.0` | How long the simulated email takes |
| `OUTBOX_PATH` | `var/outbox.log` | Where the simulated emails are written |
| `ANALYTICS_PATH` | `var/analytics.log` | One JSON line per analytics event |
| `UPLOAD_DIR` | `var/uploads` | Post images |
| `MAX_IMAGE_BYTES` | `5242880` | 5 MB |
| `REDIS_URL` | `redis://localhost:6379/0` | Redis connection (`/0` is the logical database) |
| `REDIS_MAX_CONNECTIONS` | `20` | Open connections in the client pool |
| `REDIS_SOCKET_TIMEOUT` | `1.0` | Seconds to wait for one command before calling it failed |
| `CACHE_TTL_POST` | `300` | Seconds a cached post lives |
| `CACHE_TTL_POST_LIST` | `60` | Seconds a cached anonymous post list lives |
| `CACHE_TTL_USER` | `600` | Seconds a cached user lives |
| `AUTOSAVE_TTL_SECONDS` | `86400` | Seconds an untouched autosave lives (24 h) |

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
| GET | `/` | public | Health check: database, Redis, pool, uptime, open WebSockets | |
| POST | `/api/v1/auth/register` | public | Create an account (role `user`) | 409, 422 |
| POST | `/api/v1/auth/token` | public | Log in: access and refresh tokens | 401, 403 inactive, 422, 429 |
| POST | `/api/v1/auth/refresh` | public | New token pair from a refresh token | 401, 403 |
| POST | `/api/v1/auth/logout` | public | Revoke a refresh token | 401 |
| GET | `/api/v1/auth/me` | user | The user of the token | 401, 403 |
| GET | `/api/v1/users` | admin | List users (`skip`, `limit`) | 401, 403, 422 |
| GET | `/api/v1/users/{user_id}` | admin | Get a user (`X-Cache: HIT` when from Redis) | 401, 403, 404 |
| POST | `/api/v1/users` | admin | Create a user with any role | 401, 403, 409, 422 |
| PUT | `/api/v1/users/{user_id}` | admin | Partial update: `email`, `role`, `is_active`; writes `cache:user:{id}` (write-through) | 401, 403, 404, 409, 422 |
| DELETE | `/api/v1/users/{user_id}` | admin | Delete a user without posts; removes `cache:user:{id}` | 401, 403, 404, 409 in use |
| GET | `/api/v1/categories` | public | List categories with their `post_count` | |
| GET | `/api/v1/categories/{category_id}` | public | Get a category | 404 |
| POST | `/api/v1/categories` | admin | Create a category | 401, 403, 409, 422 |
| DELETE | `/api/v1/categories/{category_id}` | admin | Delete a category; its posts stay, without category | 401, 403, 404 |
| GET | `/api/v1/posts/export` | optional | CSV of the posts you can see, streamed (`Content-Disposition: attachment`) | 401 |
| GET | `/api/v1/posts` | optional | Page of posts: published, plus your drafts (all for admin); anonymous pages are cached | 401, 422 |
| GET | `/api/v1/posts/{post_id}` | optional | Get a post (`X-Cache: HIT` when from Redis); someone else's draft is a 404 | 401, 404 |
| POST | `/api/v1/posts` | editor+ | Create a post; the author is the token's user | 401, 403, 404, 409, 422 |
| PUT | `/api/v1/posts/{post_id}` | owner | Partial update; invalidates the post and the lists | 401, 403, 404, 409, 422 |
| DELETE | `/api/v1/posts/{post_id}` | owner | Delete a post with its comments, tags and image; invalidates the post and the lists | 401, 403, 404 |
| POST | `/api/v1/posts/{post_id}/image` | owner | Upload (or replace) the image: multipart `file`, JPEG or PNG, up to 5 MB; invalidates the post | 401, 403, 404, 413, 415 |
| GET | `/api/v1/posts/{post_id}/image` | optional | The post image (`image/png` or `image/jpeg`) | 401, 404 |
| GET | `/api/v1/posts/{post_id}/comments` | optional | Comments of a post you can see | 401, 404 |
| POST | `/api/v1/posts/{post_id}/comments` | user | Comment on a post; the post author gets a notification (pub/sub + email) | 401, 403, 404, 422 |
| PUT | `/api/v1/comments/{comment_id}` | owner | Edit a comment | 401, 403, 404, 422 |
| DELETE | `/api/v1/comments/{comment_id}` | owner | Delete a comment | 401, 403, 404 |
| GET | `/api/v1/notifications` | user | Your notifications, newest first (`unread_only`, `skip`, `limit`), with `total` and `unread` | 401, 422 |
| PUT | `/api/v1/notifications/{notification_id}/read` | user | Mark one of yours as read (someone else's is a 404) | 401, 404 |
| GET | `/api/v1/autosave` | user | The autosave of the token's user; 404 when there is nothing | 401, 404, 503 |
| PUT | `/api/v1/autosave` | user | Save part of the draft in Redis (only the fields sent; unknown fields are 422) | 401, 422, 503 |
| DELETE | `/api/v1/autosave` | user | Discard the autosave (204) | 401, 503 |
| WS | `/api/v1/ws/notifications?token=<access token>` | user | Real-time notifications. First message: `{"type": "connected", "user": ..., "unread": n}`; then `{"type": "notification", "data": {...}}`. Send `ping`, get `{"type": "pong"}` | handshake 403 |

Every response carries `X-Request-ID` (send your own to trace a request) and
`X-Process-Time`. Responses that passed the rate limiter carry
`X-RateLimit-Limit`, `X-RateLimit-Remaining` and `X-RateLimit-Reset`. A 429 adds
`Retry-After`. Cached responses also carry `X-Cache`: `HIT` (from Redis),
`MISS` (from the database, now cached) or `BYPASS` (from the database and not
cached, e.g. an authenticated post list).

## Redis (Week 11)

Redis is an **optional extra**. PostgreSQL is still the source of truth. If
Redis is down, the cache misses and goes to the database, the rate limiter
fails open, notifications fall back to the local worker, and the autosave
answers 503. Nothing is lost except the ephemeral draft.

Every key has a name, a type, a TTL and an owner:

| Key | Type | TTL | Written by | Purpose |
|---|---|---|---|---|
| `cache:post:{id}` | string (JSON) | 300 s (±10%) | `app/cache.py` | A published post |
| `cache:user:{id}` | string (JSON) | 600 s (±10%) | `app/cache.py` | A user profile |
| `cache:posts:list:{skip}:{limit}:{status}:{category}:{tag}:{author}` | string (JSON) | 60 s (±10%) | `app/cache.py` | An anonymous page of posts |
| `lock:cache:post:{id}` | string | 5 s | `app/cache.py` | Stampede lock: one request rebuilds a missing key |
| `ratelimit:user:{id}:{window}` | string (counter) | 60 s | `app/middleware/rate_limit.py` | Requests this minute by user |
| `ratelimit:ip:{ip}:{window}` | string (counter) | 60 s | `app/middleware/rate_limit.py` | Requests this minute by IP |
| `ratelimit:login:{ip}` | sorted set | 60 s | `app/middleware/rate_limit.py` | Login attempts in the last minute (sliding) |
| `autosave:user:{id}` | hash | 86400 s | `app/services/autosave_service.py` | What the editor is writing |
| `notifications:user:{id}` | pub/sub channel | — | `app/tasks.py` | Live notification fan-out |

**Read-through cache.** The first `GET` goes to PostgreSQL, serialises the
response and stores it; the next one comes from Redis without touching the
database. Only responses that are the same for everyone are cached: a published
post, a user, an anonymous post list. A logged-in post list is `BYPASS`.

**Invalidation is explicit.** Every write that changes a cached value deletes
its key in the same request, before answering:

| Write | Keys invalidated |
|---|---|
| `PUT /posts/{id}`, `DELETE /posts/{id}`, `PUT /posts/{id}/image` | `cache:post:{id}` and `cache:posts:list:*` (deleted) |
| `PUT/PATCH /users/{id}` | `cache:user:{id}` (written again, write-through: the next read is a HIT) |
| `DELETE /users/{id}` | `cache:user:{id}` (deleted) |

Comments do not touch the cache: a post's cached JSON has no comment count and
comment lists are not cached. Post writes and user deletes invalidate; a user
update writes the new JSON in the same request. The TTL is the ceiling, not the
strategy. Lists are invalidated with `SCAN` (`cache:posts:list:*`), never with
`KEYS`.

**Jitter and stampede.** TTLs are randomised by ±10 % so keys created together
do not expire together. When a hot key is missing, only the request that takes
`lock:cache:post:{id}` (`SET NX EX 5`) hits the database; the others poll Redis
every 50 ms for up to a second and read the fresh value. If the builder dies,
the lock expires by itself.

**Rate limiting.** The general limit is a fixed window (`INCR` + `EXPIRE NX` in
one `MULTI`/`EXEC`): a counter per user (if the access token is valid) or per
IP, with the window number in the key so it rolls over on its own. Login uses a
sliding window (a sorted set of timestamps): 5 attempts in the last exact
minute, not 5 in the clock minute. The middleware runs before the routers and
is **fail-open**: if Redis does not answer, the request is allowed.

**Pub/sub.** A new comment stores the notification in PostgreSQL and then
`tasks.py` publishes it to `notifications:user:{id}`. Every worker runs
`realtime.listen`, subscribed to `notifications:user:*`; each one forwards the
message to its own WebSockets, so a socket gets the notification no matter which
worker handled the comment. With Redis down, `push_notification` falls back to
the local `ConnectionManager`.

**Autosave.** `PUT /autosave` writes only the fields that arrived into a Redis
hash (`HSET`) and renews the TTL in the same transaction (`MULTI`/`EXEC`); a
partial save does not erase the other fields. `GET` returns the hash and
`expires_in` (the remaining TTL). `DELETE` removes it. This is the only route
that needs Redis: without it, the answer is `503 SERVICE_UNAVAILABLE`.

## Background tasks

They run after the response is sent, in the same process:

| When | Task | Where to see it |
|---|---|---|
| Someone comments on your post | `push_notification`: publish over Redis (fallback: local WebSockets) | `scripts.ws_listen`, the test page, the log `published to N worker(s)` |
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
| `NOT_FOUND` | 404 | The resource does not exist (or is a draft you cannot see, or the autosave is empty) |
| `DUPLICATE` | 409 | A unique value that is already taken |
| `IN_USE` | 409 | A user with posts cannot be deleted |
| `FILE_TOO_LARGE` | 413 | An image over 5 MB |
| `UNSUPPORTED_MEDIA_TYPE` | 415 | Not JPEG or PNG, or the bytes don't match the declared type |
| `RATE_LIMITED` | 429 | Too many requests (per user or IP; login has its own). Comes with `Retry-After` and `X-RateLimit-*` |
| `SERVICE_UNAVAILABLE` | 503 | Redis is down and the route needs it (the autosave) |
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
│   ├── redis_client.py        # create, check and close the Redis client (Week 11)
│   ├── cache.py               # X-Cache, keys, TTLs, jitter and the stampede lock (Week 11)
│   ├── realtime.py            # ConnectionManager + pub/sub publish/listen (Week 11)
│   ├── security.py            # bcrypt (pwdlib) and JWT (PyJWT)
│   ├── permissions.py         # who can see a post, owner-or-admin rule
│   ├── exceptions.py          # PulseError and its subclasses
│   ├── tasks.py               # background tasks: pub/sub push, email, analytics
│   ├── storage.py             # post images on disk: validate, save, delete
│   ├── dependencies.py        # services per request, get_redis, get_current_user, require_role
│   ├── models/                # SQLAlchemy models (Week 7 schema + auth columns and tables)
│   ├── schemas/               # Pydantic: what comes in and what goes out
│   ├── repositories/          # SQL only: one repository per model, no commit
│   ├── services/              # business rules and the commit (post/user cache, autosave)
│   ├── routers/               # HTTP only, plus the WebSocket (ws.py) and autosave.py
│   ├── static/                # ws_client.html, the WebSocket test page
│   └── middleware/            # tracing, errors, rate limiting (Redis, Week 11)
├── scripts/                   # walkthrough, redis_tour, access_matrix, list_routes, ws_listen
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

Week 11 adds no migration: its state lives in Redis, not in PostgreSQL.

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

Week 11:

- **Redis is optional; PostgreSQL is the truth.** Every Redis read and write is
  wrapped: a failure becomes a miss, a skip or a 503, never a 500 for the rest
  of the API.
- **A cache is judged by its invalidation.** Post writes delete the keys they
  make stale, a user update writes the new JSON (write-through) and a user
  delete removes the key. The TTL only bounds a missed invalidation.
- **Only shared responses are cached.** A published post, a user, an anonymous
  list. Anything that depends on who asks is `BYPASS`.
- **Fail-open for rate limits, fail-closed for the autosave.** A limiter that
  cannot count should not block; a save that cannot save should say so.
- **Counters and caches live in Redis, not in the process.** With several
  workers the limit is shared, and a restart does not reset it.
- **Login has its own sliding window.** Five attempts in the exact last minute,
  not five in the clock minute.
- **Notifications are stored, then published.** The notification is part of the
  comment transaction; pub/sub is only the fast path to the live socket. If it
  is missed, the inbox still has it.
- **The pub/sub listener reconnects by itself.** A `while True` with a one
  second backoff: Redis can restart without restarting the API.
- **The autosave is a hash, not a row.** It is ephemeral, per user, and never
  appears in any list; `HSET` touches only the fields that arrived.

Week 10:

- **One versioned router.** Each router has its own prefix (`/posts`); `/api/v1`
  is set once, in `app/api.py`. A `v2` would be a second router.
- **Notifications are stored, then pushed** (now over Redis pub/sub; the
  fallback keeps the local worker working).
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
- **Fail fast at startup**: no database, no app. Redis is the exception: the
  app starts degraded.
- **Middleware order matters.** The last one registered is the outermost:
  CORS (outermost), tracing, errors, rate limiting (innermost). So a 429 or a
  500 still carries CORS headers and `X-Request-ID`, and is logged.
- **Rate limits are now shared** through Redis (erased the Week 10 in-memory
  note); the WebSocket fan-out is shared through pub/sub.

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

## Redis in the terminal

```bash
docker exec pulse-redis redis-cli PING
docker exec pulse-redis redis-cli KEYS '*'                       # dev only: use SCAN in production
docker exec pulse-redis redis-cli TYPE cache:post:1
docker exec pulse-redis redis-cli TTL cache:post:1
docker exec pulse-redis redis-cli GET cache:post:1
docker exec pulse-redis redis-cli HGETALL autosave:user:2
docker exec pulse-redis redis-cli ZCARD ratelimit:login:127.0.0.1
docker exec pulse-redis redis-cli PUBSUB NUMPAT                  # workers listening to pub/sub
docker exec pulse-redis redis-cli FLUSHDB                        # dev only
```

## Not implemented yet

A Redis cluster or Sentinel, Redis persistence for the autosave, caching and
invalidating post lists by tag, a shared counter of cache hits and 429s, a
persistent task queue for emails, a real email provider, image resizing, a
scheduled cleanup of expired refresh tokens, and revoking an access token
before it expires.
