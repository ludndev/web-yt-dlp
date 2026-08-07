# web-yt-dlp

A small self-hosted web app for downloading videos (YouTube and anything
else [`yt-dlp`](https://github.com/yt-dlp/yt-dlp) supports), with live
progress, automatic archiving to S3-compatible object storage, and
optional Telegram notifications. No authentication — designed to run on
your own trusted network/server.

## How it works

```
 Browser                Flask API              Celery worker            Redis                S3 / MinIO         Telegram
   │  POST /api/download    │                         │                    │                       │                  │
   ├───────────────────────►│  validate URL           │                    │                       │                  │
   │                        ├────────────────────────►│ create task record │                       │                  │
   │  202 {task_id}         │                         ├───────────────────►│                       │                  │
   │◄───────────────────────┤                         │                    │                       │                  │
   │                        │                         │ yt-dlp download    │                       │                  │
   │  GET /api/stream/:id   │                         │ (progress_hooks)   │                       │                  │
   ├───────────────────────►│  poll task record        ├───────────────────►│                       │                  │
   │  SSE: status/%/speed   │◄────────────────────────┤                    │                       │                  │
   │◄───────────────────────┤                         │ upload to bucket   │                       │                  │
   │                        │                         ├─────────────────────────────────────────────►│                  │
   │                        │                         │ delete local file  │                       │                  │
   │                        │                         │ notify (optional)  │                       │                  │
   │                        │                         ├─────────────────────────────────────────────────────────────────►│
   │  SSE: done + link      │                         │                    │                       │                  │
   │◄───────────────────────┤                         │                    │                       │                  │
```

1. The browser posts a URL to the Flask API, which validates it and
   enqueues a Celery task, returning a `task_id` immediately.
2. A Celery worker downloads the video via yt-dlp's Python API (never a
   shell), reporting progress through `progress_hooks` into a Redis hash.
3. The frontend opens a Server-Sent Events (SSE) connection and renders
   live status/percent/speed/ETA.
4. On completion the worker uploads the file to the configured S3-compatible
   bucket, deletes the local copy (always, even on failure), and — if
   requested — fires a best-effort Telegram notification.
5. The frontend shows a signed download link once the task reaches `done`.

## Stack

- **Backend**: Flask + Celery + Redis (broker and task-state store)
- **Downloader**: `yt-dlp`, run only inside Celery workers
- **Storage**: any S3-compatible endpoint via `boto3` (MinIO by default,
  also works with Cloudflare R2, Hetzner Object Storage, AWS S3, ...)
- **Frontend**: Next.js (App Router) + Tailwind CSS + shadcn/ui-style components
- **Notifications**: Telegram Bot API (optional)

## Quickstart

Requires Docker and Docker Compose.

```bash
make up
```

This copies `.env.example` to `.env` (if missing), builds all images, and
starts everything:

- Frontend: http://localhost:3000
- Backend API: http://localhost:8000
- MinIO console: http://localhost:9001 (`minioadmin` / `minioadmin` by default,
  bound to `127.0.0.1` only - see [Security notes](#security-notes))

The `downloads` bucket is created automatically on first start — nothing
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
| `REDIS_URL` | `redis://redis:6379/0` | Broker + task-state store |
| `S3_ENDPOINT_URL` | `http://minio:9000` | S3 endpoint the backend/worker use internally |
| `S3_PUBLIC_ENDPOINT_URL` | `http://localhost:9000` | S3 endpoint used only to *sign* the download link handed to the browser - must be reachable from wherever the browser runs. Defaults to `S3_ENDPOINT_URL` if unset (fine when both are already the same, e.g. no Docker) |
| `S3_BUCKET` | `downloads` | Bucket for finished downloads |
| `S3_ACCESS_KEY` / `S3_SECRET_KEY` | `minioadmin` / `minioadmin` | Storage credentials |
| `S3_PRESIGNED_URL_EXPIRY` | `86400` | Seconds a download *link* stays valid - the underlying object is **not** deleted when this expires, see [Security notes](#security-notes) |
| `DOWNLOAD_DIR` | `/data/downloads` | Local scratch space before upload |
| `MAX_FILE_SIZE` | `2147483648` (2GB) | Max accepted download size, `0` = unlimited |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | *(empty)* | Optional; notifications stay disabled until both are set |
| `CORS_ORIGINS` | `http://localhost:3000` | Comma-separated origins allowed to call the API |
| `DOWNLOAD_RATE_LIMIT` | `10` | Max `POST /api/download` requests per client IP per window, `0` = unlimited |
| `DOWNLOAD_RATE_LIMIT_WINDOW_SECONDS` | `60` | Window size (seconds) for the rate limit above |

### Telegram notifications

Leave `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` empty to disable the
feature entirely — the frontend hides the toggle (via `GET /api/config`)
and the backend never attempts to send anything. When both are set, users
can opt in per-download; sending happens in its own Celery task and never
blocks or fails the main download/upload flow (errors are logged, not
raised).

## API

| Endpoint | Description |
|---|---|
| `POST /api/download` | `{ "url": "...", "notify_telegram": false }` → `202 { "task_id": "..." }` |
| `GET /api/status/<task_id>` | Current task state as JSON |
| `GET /api/stream/<task_id>` | Server-Sent Events stream of task state until `done`/`failed` |
| `GET /api/config` | Non-secret config the frontend needs (e.g. is Telegram enabled) |
| `GET /api/health` | Liveness check |

Task states: `pending` → `downloading` → `uploading` → `done` / `failed`.

## Development

Backend (outside Docker):

```bash
cd backend
pip install -r requirements-dev.txt
python -m pytest -v          # tests (Redis/yt-dlp/boto3/Telegram all mocked, no infra needed)
FLASK_APP=wsgi.py flask run  # requires a running Redis + MinIO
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
- MinIO's API (`9000`) and admin console (`9001`) are bound to
  `127.0.0.1` only by default in `docker-compose.yml`, since MinIO ships
  with default `minioadmin`/`minioadmin` credentials. Change
  `S3_ACCESS_KEY`/`S3_SECRET_KEY` (and reconsider the bind) before
  exposing this beyond your own machine.
