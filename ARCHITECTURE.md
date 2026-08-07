# web-yt-dlp Architecture

## Purpose

web-yt-dlp is a self-hosted system for submitting a video URL, downloading the media with yt-dlp, archiving the finished file to S3-compatible object storage, and exposing the result back to the user through a signed link and an optional browser player.

The design goal is to keep the public surface very small while still supporting the whole lifecycle of a download:

1. Accept a URL from the browser.
2. Validate that the URL is safe to fetch.
3. Estimate whether the download is acceptable before starting work.
4. Download in the background and stream progress to the UI.
5. Upload the final file to object storage.
6. Remove local scratch files.
7. Optionally notify Telegram.
8. Let the user download or play the finished file.

## High-Level Topology

```mermaid
flowchart LR
  Browser[Browser]
  Nginx[Nginx / single entry point]
  Frontend[Next.js frontend]
  Backend[Flask API]
  Worker[Celery worker]
  Redis[(Redis)]
  Storage[(RustFS / S3)]
  Telegram[Telegram Bot API]

  Browser --> Nginx
  Nginx --> Frontend
  Nginx --> Backend
  Nginx --> Storage

  Frontend --> Backend
  Backend --> Redis
  Backend --> Worker
  Worker --> Redis
  Worker --> Storage
  Worker --> Telegram
  Browser --> Storage
```

nginx is the only intended public entry point. The frontend, backend, Redis, worker, and storage backend are meant to stay behind that boundary.

## Main Runtime Services

### Frontend

Next.js App Router frontend responsible for:

- submitting downloads
- showing the download queue and task cards
- gating the interface behind an optional password/API key
- opening the player tab for completed tasks
- keeping auth headers on JSON and SSE requests

### Backend

Flask API responsible for:

- validating URLs
- enforcing optional API-key protection
- rate limiting download submissions
- estimating download size before the job starts
- queueing Celery tasks
- exposing live task state over JSON and SSE
- generating presigned download URLs

### Worker

Celery worker responsible for:

- downloading with yt-dlp
- enforcing the max-size policy during the real transfer
- uploading the file to S3-compatible storage
- cleaning up the local scratch directory
- optionally sending Telegram notifications

### Redis

Redis stores:

- the task record for each download
- progress updates and terminal state
- fixed-window rate-limit counters

### Object Storage

RustFS is the default S3-compatible backend, but the code is built to work with other S3-compatible providers too.

## Core Data Model

### Task Record

Each download has one Redis hash keyed by `task:<task_id>`.

Stored fields include:

- `task_id`: server-generated UUID
- `status`: `pending`, `downloading`, `uploading`, `done`, or `failed`
- `url`: the original submitted URL
- `notify_telegram`: whether the user requested notification
- `percent`: progress percent as a string in Redis, converted to number by the API
- `speed`: human-readable yt-dlp transfer speed
- `eta`: human-readable ETA
- `filename`: final file name when known
- `error`: safe error message for the UI
- `download_url`: signed S3 URL once the job is done
- `created_at`: creation timestamp
- `updated_at`: latest update timestamp

The hash is refreshed on every update and has a TTL, so stale records eventually expire.

### Public Task View

The API never exposes the raw Redis hash directly. It shapes the record into a smaller public view used by `/api/status/:taskId` and `/api/stream/:taskId`.

### Config Payload

`GET /api/config` exposes only non-secret runtime values:

- whether Telegram is enabled
- the current max file size

That endpoint is used by the frontend to decide whether to show the Telegram toggle and to render expected limits.

## Request and Download Flow

### 1. User submits a download

The main screen lets the user enter:

- the video URL
- an optional yt-dlp download spec
- an optional Telegram notification toggle

If API-key protection is enabled, the page must be unlocked first.

The frontend sends a POST to `/api/download` with:

- `url`
- `notify_telegram`
- `download_spec` when the user overrides the default yt-dlp selector

### 2. Backend validation

The backend processes the request in this order:

1. Optional API-key check.
2. IP-based rate limit check.
3. URL validation.
4. Download-size preflight using yt-dlp metadata and the effective format selector.
5. Preview extraction for the task card.
6. Celery enqueue.

If the estimated size is larger than `MAX_FILE_SIZE`, the request fails before the job is queued.

### 3. Worker download

The worker receives the task and:

1. creates a scratch directory
2. marks the task as `downloading`
3. downloads with yt-dlp using the selected format spec
4. updates progress through a hook into Redis
5. checks the final file size again on disk
6. marks the task `uploading`
7. uploads to S3
8. generates a presigned download URL
9. marks the task `done`
10. cleans up the local directory in a `finally` block

### 4. UI updates

The frontend listens to `/api/stream/:taskId` with SSE and also allows polling `/api/status/:taskId` for the player page.

When the task becomes `done`, the card shows:

- the download link
- the Play button

The Play button opens a new tab with the player page.

## Important Dynamic Rules

### URL Safety

The submitted URL must be a plain `http` or `https` URL.

The validator rejects:

- empty input
- overly long input
- non-http(s) schemes
- malformed URLs
- hostname resolution to private, loopback, link-local, reserved, multicast, or unspecified addresses

This is a mitigation against SSRF-to-exfiltration.

### Rate Limiting

`POST /api/download` is rate-limited per client IP using Redis.

This is meant to stop trivial abuse, not to be a full abuse-prevention system.

### Max File Size

The size policy is enforced in three places:

1. A preflight estimate before the task is enqueued.
2. The yt-dlp progress hook while bytes are actually downloaded.
3. A final on-disk `os.path.getsize()` check before upload.

This layered approach exists because yt-dlp can learn size early in some cases, but not all; fragmented or chunked downloads can bypass Content-Length-based checks, so the progress hook is the real safety net.

### Download Spec

The app has a default yt-dlp format selector, but the frontend can send a custom `download_spec` in the request body.

The same selector is used for:

- size estimation
- preview extraction
- the actual worker download

That keeps the frontend preview, the limit check, and the real download aligned.

### API Key Password Mode

If `API_KEY` is set in the environment:

- the frontend must send it as `X-API-Key`
- the backend rejects requests without the matching header
- the browser stores the key locally so it can reuse it across requests

This is intentionally password-like, not user/account-based authentication.

### Telegram Notifications

Telegram stays disabled unless both `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` are configured.

When enabled, notification dispatch runs in its own Celery task so it cannot block or break the main download flow.

## Screens and User Surfaces

### Home Screen

File: `frontend/app/page.tsx`

This is the main user screen.

It contains:

- the app title and description
- the optional API-key password gate
- the download form
- the list of recent tasks stored in local storage

Behavior:

- on load it fetches configuration from `/api/config`
- if API-key protection is enabled and the key is missing or wrong, it shows the password prompt
- if unlocked, it shows the download form
- completed and in-progress tasks are restored from local storage

### Download Form

File: `frontend/components/DownloadForm.tsx`

This is the form for creating a new download.

Fields:

- video URL
- optional download spec
- optional Telegram toggle when Telegram is enabled server-side

Behavior:

- validates that the URL is non-empty before submission
- sends the request to the backend
- clears the form after successful enqueue
- forwards the preview payload to the task card

### Task Card

File: `frontend/components/TaskCard.tsx`

Each card represents one queued or completed task.

It shows:

- thumbnail
- title
- channel
- estimated size when available
- duration when available
- live status label
- percent / speed / ETA while downloading
- error message on failure
- download link when done
- Play button when done

Behavior:

- opens an SSE stream to follow task updates
- uses the same API key as the rest of the frontend
- auto-closes when the task reaches a terminal state
- opens the player tab only after the task is done

### Player Tab

Route: `/player/[taskId]`

Files:

- `frontend/app/player/[taskId]/page.tsx`
- `frontend/components/VideoPlayer.tsx`

This page opens in a new browser tab.

It:

- reads the task id from the route
- fetches the task status with auth headers
- refuses playback until the task is `done`
- feeds the signed download URL into Video.js

The player tab is separate from the main dashboard so it can be opened independently while preserving the current task list in the original tab.

### Swagger UI

Route: `/api/docs`

This is an operational/developer surface, not the user download flow.

It renders the static OpenAPI spec served at `/api/openapi.json`.

### RustFS Console

Route: `http://localhost:9001`

This is an admin/debug surface for the storage backend, not part of the app flow itself.

## Backend Modules

### `backend/app/routes.py`

Owns the HTTP API:

- health
- openapi
- config
- download creation
- status lookup
- SSE streaming

It also owns:

- API-key enforcement
- client-IP extraction for rate limiting
- shaping the public task payload

### `backend/app/tasks.py`

Owns the background worker flow:

- download orchestration
- yt-dlp progress hook
- max-size enforcement during transfer
- file discovery after yt-dlp finishes
- S3 upload
- presigned URL generation
- Telegram notification dispatch

### `backend/app/progress.py`

Owns the Redis task schema and state transitions.

### `backend/app/utils.py`

Owns yt-dlp metadata extraction and download-size estimation.

### `backend/app/validators.py`

Owns URL validation and SSRF mitigation.

### `backend/app/s3_client.py`

Owns S3 client creation, bucket provisioning, uploads, and presigned URLs.

### `backend/app/telegram.py`

Owns optional Telegram messaging and token redaction.

### `backend/app/config.py`

Owns environment-driven configuration with defaults.

## Frontend Modules

### `frontend/lib/api.ts`

Owns typed API calls and browser-side auth header handling.

Important details:

- stores the API key in browser local storage
- adds `X-API-Key` to JSON requests and SSE requests
- exposes typed helpers for config, task status, and download creation

### `frontend/app/layout.tsx`

Defines the global HTML shell, metadata, and base document structure.

### `frontend/app/globals.css`

Defines the theme tokens and base styles used by the app.

### `frontend/components/ui/*`

Small reusable primitives for buttons, cards, inputs, labels, progress, and switches.

These are presentation helpers only; the data flow lives in the higher-level components.

## Data Lifetime

### URL

The source URL exists in three places:

- the browser form state
- the Redis task record
- the worker process while yt-dlp runs

### Preview Metadata

Preview data is returned once by the backend and stored in local storage together with the task id so the card can be reconstructed after reload.

### Progress Data

Progress lives in Redis only and is updated continuously by the worker.

### Final Download URL

The presigned URL exists only after the worker finishes successfully and is stored in the task record for the UI to read.

### Local Scratch File

The worker uses local disk only as a temporary staging area.

It is always deleted after the task ends, success or failure.

## Failure Modes and Recovery

### Invalid URL

The request fails immediately with a 400.

### Unsafe Host

The request fails immediately with a 400.

### Rate Limit Exceeded

The request fails immediately with a 429.

### Estimated Size Too Large

The request fails immediately with a 400 before enqueue.

### Download Failure

The worker marks the task as failed and exposes a safe error message to the UI.

### Storage Failure

The worker marks the task as failed, logs the full server-side detail, and shows only a generic message to the client unless the error is explicitly client-safe.

### Telegram Failure

Notification failure is swallowed and logged; it does not affect the download result.

### SSE Disconnect

The frontend reconnects for brief issues and only gives up after repeated failures.

## Nice-to-Have Improvements

These are intentionally not required for the current working system, but they would improve the product:

1. A richer player page with subtitle support, playback speed controls, and better poster metadata.
2. A selectable format browser instead of a freeform download spec string.
3. A task history page with filtering, search, and explicit cleanup controls.
4. Automatic cleanup of old S3 objects through a lifecycle job or sweeper.
5. A worker-side orphan reaper for stale scratch directories.
6. More detailed URL safety around redirects and DNS rebinding through an egress proxy or allowlist.
7. Better auth UX, such as a remembered unlock state with expiry and a visible lock indicator.
8. A shareable task page so completed downloads can be reopened by id alone.
9. More granular progress for merged video/audio downloads, including bitrate and file size estimates in the UI.
10. A real settings page for public URL, API key, Telegram status, and max-size policy instead of environment-only configuration.

## Operational Summary

The system is intentionally simple in shape but layered in protection:

- browser entry is centralized behind nginx
- API access can be password-protected
- URL input is validated before yt-dlp sees it
- download size is checked before and during transfer
- state is durable in Redis
- the final file is archived off the local disk
- the UI has a download path and a playback path for the finished asset

That combination keeps the app practical for self-hosting while still leaving clear seams for future growth.