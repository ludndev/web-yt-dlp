# web-yt-dlp

A small self-hosted web app for downloading videos (YouTube and anything
else [`yt-dlp`](https://github.com/yt-dlp/yt-dlp) supports), with live
progress, automatic archiving to S3-compatible object storage, optional
Telegram notifications, optional API-key protection for the web/API
surface, and a browser player tab for finished downloads.

## How it works

nginx is the single entry point (`127.0.0.1:8080`) and routes purely by
path — everything else in `docker-compose.yml` is unreachable from
outside the docker network:

```
                    ┌────────────────────────── nginx :8080 ──────────────────────────┐
                    │        /            /api/*                    /storage/*        │
 Browser ──────────►│        │              │                            │            │
                    └────────┼──────────────┼────────────────────────────┼────────────┘
                              ▼              ▼                            ▼
                         frontend        backend (Flask)               RustFS
                        (Next.js)             │                    (S3-compatible)
                                               │                            ▲
                                               ▼                            │
                                          Celery worker ────── yt-dlp ──────┤
                                               │                    upload after
                                               ▼                      download
                                             Redis                         │
                                        (task state,               delete local
                                         rate limit)                  file always
                                               │
                                               ▼ (optional)
                                           Telegram
```

1. The browser posts a URL to `POST /api/download`, which validates it and
   enqueues a Celery task, returning a `task_id` immediately.
2. A Celery worker downloads the video via yt-dlp's Python API (never a
   shell), reporting progress through `progress_hooks` into a Redis hash.
3. The frontend opens a Server-Sent Events (SSE) connection to
   `/api/stream/:id` and renders live status/percent/speed/ETA.
4. On completion the worker uploads the file to the configured S3-compatible
   bucket, deletes the local copy (always, even on failure), and — if
   requested — fires a best-effort Telegram notification.
5. The frontend shows a signed download link once the task reaches `done`
   — the link itself also goes through nginx, at `/storage/...`.

## Stack

- **Backend**: Flask + Celery + Redis (broker and task-state store)
- **Downloader**: `yt-dlp`, run only inside Celery workers
- **Storage**: any S3-compatible endpoint via `boto3` (RustFS by default,
  also works with MinIO, Cloudflare R2, Hetzner Object Storage, AWS S3, ...)
- **Frontend**: Next.js (App Router) + Tailwind CSS + shadcn/ui-style components
- **Reverse proxy**: nginx — single entry point on `127.0.0.1:8080`,
  routes `/` to the frontend, `/api/` to the backend, `/storage/` to
  object storage
- **API docs**: OpenAPI 3.0 spec + Swagger UI at `/api/docs`
- **Notifications**: Telegram Bot API (optional)

## Quickstart

Requires Docker and Docker Compose.

```bash
make up
```

This copies `.env.example` to `.env` (if missing), builds all images, and
starts everything behind a single port:

- App: http://localhost:8080 (nginx: frontend at `/`, API at `/api`, S3
  downloads at `/storage`)
- API docs (Swagger UI): http://localhost:8080/api/docs
- RustFS console: http://localhost:9001 (`rustfsadmin` / `rustfsadmin` by
  default, bound to `127.0.0.1` only - see [Security notes](#security-notes))

The `storage` bucket is created automatically on first start — nothing
to configure. Paste a video URL in the frontend and go.

Other commands:

```bash
make help     # list all commands
make logs     # follow logs for every service
make test     # run the backend test suite
make lint     # lint backend (ruff) and frontend (next lint)
make down     # stop everything
make clean    # stop, remove volumes, and delete local build artifacts
```

## Configuration

All configuration is via environment variables (see `.env.example` for the
full list with defaults). Nothing is required to get started locally.

| Variable | Default | Purpose |
|---|---|---|
| `PUBLIC_URL` | *(empty)* | The URL the **browser** uses to reach this app, if different from `http://localhost:8080` - e.g. behind a Cloudflare Tunnel or another reverse proxy. Fills in the default for the next three variables; see [Running behind a tunnel/reverse proxy](#running-behind-a-tunnelreverse-proxy) |
| `REDIS_URL` | `redis://redis:6379/0` | Broker + task-state store |
| `S3_ENDPOINT_URL` | `http://rustfs:9000` | S3 endpoint the backend/worker use internally |
| `S3_PUBLIC_ENDPOINT_URL` | *(empty → `PUBLIC_URL` → `http://localhost:8080`)* | S3 endpoint used only to *sign* the download link handed to the browser - must be reachable from wherever the browser runs. In docker-compose this is nginx (`/storage`, see [How it works](#how-it-works)), not RustFS directly |
| `S3_BUCKET` | `storage` | Bucket for finished downloads. Also the `/storage` path segment browsers request through nginx - see `nginx/nginx.conf` if you ever rename it |
| `S3_ACCESS_KEY` / `S3_SECRET_KEY` | `rustfsadmin` / `rustfsadmin` | Storage credentials |
| `S3_PRESIGNED_URL_EXPIRY` | `86400` | Seconds a download *link* stays valid - the underlying object is **not** deleted when this expires, see [Security notes](#security-notes) |
| `DOWNLOAD_DIR` | `/data/downloads` | Local scratch space before upload |
| `MAX_FILE_SIZE` | `2147483648` (2GB) | Max accepted download size, `0` = unlimited |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | *(empty)* | Optional; notifications stay disabled until both are set |
| `CORS_ORIGINS` | *(empty → `http://localhost:3000,http://localhost:8080` + `PUBLIC_URL` if set)* | Comma-separated origins allowed to call the API |
| `NEXT_PUBLIC_API_URL` | *(empty → `PUBLIC_URL` → `http://localhost:8080`)* | Base URL the **browser** uses to reach the API (baked into the frontend at build time) |
| `DOWNLOAD_RATE_LIMIT` | `10` | Max `POST /api/download` requests per client IP per window, `0` = unlimited |
| `DOWNLOAD_RATE_LIMIT_WINDOW_SECONDS` | `60` | Window size (seconds) for the rate limit above |

### Running behind a tunnel/reverse proxy

By default everything assumes the browser and the server are the same
machine (`http://localhost:8080`). If you're reaching this app through a
Cloudflare Tunnel, another reverse proxy, or just a domain pointed at the
server, the browser needs your actual public URL instead - otherwise its
API calls and S3 download links try to hit `localhost` on the *browser's*
machine, which isn't the server at all.

Set one variable in `.env`:

```bash
PUBLIC_URL=https://downloads.example.com
```

and rebuild/restart (`make up`, which passes `--build` so the frontend
picks up the new build-time URL). This becomes the default for
`S3_PUBLIC_ENDPOINT_URL`, `CORS_ORIGINS`, and `NEXT_PUBLIC_API_URL` - no
need to set those individually unless one of them genuinely needs to
differ from the others (e.g. the API on a different subdomain than the
frontend), in which case set that one specifically and it takes
precedence over `PUBLIC_URL`.

nginx itself needs no configuration for this: it doesn't check the
incoming `Host` header, so it accepts traffic arriving via any hostname,
tunnel included.

### Telegram notifications

Leave `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` empty to disable the
feature entirely — the frontend hides the toggle (via `GET /api/config`)
and the backend never attempts to send anything. When both are set, users
can opt in per-download; sending happens in its own Celery task and never
blocks or fails the main download/upload flow (errors are logged, not
raised).

## API

Interactive docs (Swagger UI): http://localhost:8080/api/docs, backed by
a static OpenAPI 3.0 spec at `/api/openapi.json` (`backend/app/openapi.py`
- hand-written, kept in sync with `backend/app/routes.py` by hand rather
than generated, since the API is small and doesn't use a schema library).

| Endpoint | Description |
|---|---|
| `POST /api/download` | `{ "url": "...", "notify_telegram": false, "download_spec": "..." }` → `202 { "task_id": "..." }` (or `400` if the estimated download exceeds `MAX_FILE_SIZE`, `429` if rate-limited) |
| `GET /api/status/<task_id>` | Current task state as JSON |
| `GET /api/stream/<task_id>` | Server-Sent Events stream of task state until `done`/`failed` |
| `GET /api/config` | Non-secret config the frontend needs (e.g. is Telegram enabled) |
| `GET /api/health` | Liveness check |
| `GET /api/docs` | Swagger UI |
| `GET /api/openapi.json` | Raw OpenAPI 3.0 spec |

Task states: `pending` → `downloading` → `uploading` → `done` / `failed`.

## Development

Backend (outside Docker):

```bash
cd backend
pip install -r requirements-dev.txt
python -m pytest -v          # tests (Redis/yt-dlp/boto3/Telegram all mocked, no infra needed)
FLASK_APP=wsgi.py flask run  # requires a running Redis + RustFS (or any S3-compatible store)
```

Frontend:

```bash
cd frontend
npm install
npm run dev
```

## Security notes

- Submitted URLs are validated to be plain `http(s)` links before ever
  reaching yt-dlp; yt-dlp is only ever invoked through its Python API
  (`YoutubeDL(...).download(...)`), never a shell command, so there's no
  command-injection surface from the URL.
- **SSRF**: yt-dlp's generic extractor will treat any URL whose response
  doesn't look like HTML as a direct media file — pointed at an internal
  service, this app would happily download and re-upload it, handing the
  requester a signed link to read the response back. `validate_video_url`
  resolves the hostname and rejects anything that maps to a
  private/loopback/link-local/reserved address (including the cloud
  metadata IP `169.254.169.254`). This is a mitigation, not a complete
  guarantee: it doesn't protect against DNS rebinding (the name resolving
  differently between this check and the worker's own request) or
  SSRF-via-redirect. Closing that fully needs an egress allowlist/proxy at
  the network level, which is out of scope for this app's code.
- `MAX_FILE_SIZE` is enforced from the progress hook (checked against
  bytes actually written, summed across every file yt-dlp downloads for
  the task — not just whichever one is currently in flight, since the
  default `bestvideo+bestaudio` format selection downloads video and
  audio as two separate files with independent byte counters), not just
  yt-dlp's built-in `max_filesize` option, since the latter only checks a
  known `Content-Length` up front and doesn't catch chunked/fragmented
  (e.g. HLS) downloads. A final `os.path.getsize()` check runs as a
  backstop immediately before upload, in case anything upstream of it
  (e.g. ffmpeg's merge step) still produced an oversized file.
- S3 and Telegram credentials are read only from environment variables,
  never logged, and never returned to the frontend. Telegram error
  logging redacts the bot token, which `requests` exceptions would
  otherwise embed (it's part of the request URL).
- Uploaded object keys are namespaced by a server-generated task id and
  only the file's basename is used, as defense in depth against
  path-like filenames.
- Local downloaded files are always removed after the task finishes,
  success or failure, via a `finally` block. Known gap: if a worker
  process is killed outright (OOM, `docker kill`, host crash) mid-task,
  its task directory is orphaned on disk — there's no periodic reaper.
  For long-running deployments, consider a cron/Celery-beat job that
  clears subdirectories of `DOWNLOAD_DIR` older than the task TTL.
- **Uploaded S3 objects are never deleted automatically.**
  `S3_PRESIGNED_URL_EXPIRY` only expires the *link* handed to the
  browser — the object itself stays in the bucket indefinitely. For any
  deployment that runs for a while, set up a bucket lifecycle rule (most
  S3-compatible stores, including MinIO, support this) or a periodic
  sweeper to reclaim storage; this app doesn't ship one.
- Each open SSE connection (`/api/stream/<id>`) holds one gunicorn thread
  for its whole lifetime (a blocking poll loop, not async I/O) — size
  `--threads` in `backend/Dockerfile` to the deployment's expected number
  of concurrent viewers. A periodic `: ping` heartbeat comment is sent
  even while a task's status is unchanged (e.g. still queued), so an
  abandoned/disconnected client is noticed (and its thread freed) via a
  failed write instead of holding the thread until
  `_SSE_MAX_DURATION_SECONDS` (6h).
- `POST /api/download` is rate-limited per client IP (fixed window via
  Redis, `DOWNLOAD_RATE_LIMIT` / `DOWNLOAD_RATE_LIMIT_WINDOW_SECONDS`) —
  there's still no auth, but this stops trivial abuse (unbounded Celery
  jobs / downloads / Telegram notifications from a single client).
- Internal exception details (filesystem paths, S3 endpoint/bucket
  names, stack traces) are always logged server-side but never returned
  to API clients verbatim. Only a small, deliberately-authored set of
  exception messages (yt-dlp's own user-facing errors, and this app's own
  size-limit/download-failed errors) is surfaced through
  `/api/status`/`/api/stream`; anything else becomes a generic
  "internal error" message.
- **Everything is bound to `127.0.0.1` by default.** nginx (`8080`) is the
  only intended entry point; the frontend and backend containers don't
  publish a host port at all (only reachable through nginx or the docker
  network). RustFS's API (`9000`) and console (`9001`) are also loopback-
  only, kept as direct ports alongside the `/storage` nginx route for
  local admin/debugging (`mc`, the console UI) - RustFS ships with
  well-known default `rustfsadmin`/`rustfsadmin` credentials, so change
  `S3_ACCESS_KEY`/`S3_SECRET_KEY` before exposing any of this beyond your
  own machine (e.g. binding nginx wider to reach it from another host).
- **nginx and SigV4**: presigned S3 URLs are signed over the exact
  request path and Host header. The `/storage/` nginx location forwards
  to RustFS byte-for-byte unmodified (no rewrite) specifically so those
  signatures stay valid - see the comment in `nginx/nginx.conf`. This
  only works because `S3_BUCKET` is itself named `storage`, matching the
  path prefix; renaming one without the other breaks download links.
