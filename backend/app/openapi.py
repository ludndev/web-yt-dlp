"""Static OpenAPI 3.0 spec for the API, served at /api/openapi.json and
rendered by Swagger UI at /api/docs (see app/__init__.py).

Hand-written rather than generated: the API is five small routes and
doesn't use a schema/validation library (marshmallow, pydantic, ...) that
would make auto-generation pay for itself. Keep this in sync with
app/routes.py when either changes.
"""

TASK_STATUS_SCHEMA = {
    "type": "object",
    "properties": {
        "task_id": {"type": "string", "format": "uuid", "nullable": True},
        "status": {
            "type": "string",
            "enum": ["pending", "downloading", "uploading", "done", "failed"],
        },
        "percent": {"type": "number", "example": 42.5},
        "speed": {"type": "string", "example": "1.2MiB/s"},
        "eta": {"type": "string", "example": "00:05"},
        "filename": {"type": "string"},
        "error": {"type": "string"},
        "download_url": {"type": "string", "format": "uri"},
    },
}

ERROR_SCHEMA = {
    "type": "object",
    "properties": {"error": {"type": "string"}},
    "required": ["error"],
}

OPENAPI_SPEC = {
    "openapi": "3.0.3",
    "info": {
        "title": "web-yt-dlp API",
        "version": "1.0.0",
        "description": (
            "Submit a video URL, track its download/upload progress, and "
            "get back a link to the archived file. When API_KEY is set, "
            "clients must send it as the X-API-Key header on API requests."
        ),
    },
    "servers": [{"url": "/api", "description": "Same-origin, behind nginx at /api"}],
    "paths": {
        "/health": {
            "get": {
                "summary": "Liveness check",
                "responses": {
                    "200": {
                        "description": "OK",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {"status": {"type": "string", "example": "ok"}},
                                }
                            }
                        },
                    }
                },
            }
        },
        "/config": {
            "get": {
                "summary": "Non-secret config the frontend needs to render itself",
                "responses": {
                    "200": {
                        "description": "OK",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "telegram_enabled": {"type": "boolean"},
                                        "max_file_size": {
                                            "type": "integer",
                                            "description": "Bytes; 0 means unlimited.",
                                        },
                                    },
                                }
                            }
                        },
                    }
                },
            }
        },
        "/download": {
            "post": {
                "summary": "Queue a video for download",
                "description": (
                    "Validates the URL, enqueues a Celery task, and returns "
                    "immediately - use GET /status/{task_id} or "
                    "GET /stream/{task_id} to track it."
                ),
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "required": ["url"],
                                "properties": {
                                    "url": {
                                        "type": "string",
                                        "format": "uri",
                                        "example": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                                    },
                                    "download_spec": {
                                        "type": "string",
                                        "description": (
                                            "Optional yt-dlp format selector overriding the server default."
                                        ),
                                        "example": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
                                    },
                                    "notify_telegram": {
                                        "type": "boolean",
                                        "default": False,
                                        "description": (
                                            "Ignored (treated as false) unless Telegram "
                                            "notifications are configured server-side - "
                                            "see GET /config."
                                        ),
                                    },
                                },
                            }
                        }
                    },
                },
                "responses": {
                    "202": {
                        "description": "Accepted - task queued",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {"task_id": {"type": "string", "format": "uuid"}},
                                }
                            }
                        },
                    },
                    "400": {
                        "description": "Invalid URL",
                        "content": {"application/json": {"schema": ERROR_SCHEMA}},
                    },
                    "429": {
                        "description": "Rate limit exceeded for this client IP",
                        "content": {"application/json": {"schema": ERROR_SCHEMA}},
                    },
                },
            }
        },
        "/status/{task_id}": {
            "get": {
                "summary": "Current state of a task",
                "parameters": [
                    {
                        "name": "task_id",
                        "in": "path",
                        "required": True,
                        "schema": {"type": "string", "format": "uuid"},
                    }
                ],
                "responses": {
                    "200": {
                        "description": "OK",
                        "content": {"application/json": {"schema": TASK_STATUS_SCHEMA}},
                    },
                    "404": {
                        "description": "Unknown or expired task",
                        "content": {"application/json": {"schema": ERROR_SCHEMA}},
                    },
                },
            }
        },
        "/stream/{task_id}": {
            "get": {
                "summary": "Live task progress via Server-Sent Events",
                "description": (
                    "text/event-stream: one `data: {json matching TaskStatus}\\n\\n` "
                    "event per state change, periodic `: ping` heartbeats while "
                    "unchanged, closes after a terminal status (done/failed) or "
                    "after 6 hours."
                ),
                "parameters": [
                    {
                        "name": "task_id",
                        "in": "path",
                        "required": True,
                        "schema": {"type": "string", "format": "uuid"},
                    }
                ],
                "responses": {
                    "200": {
                        "description": "SSE stream",
                        "content": {"text/event-stream": {"schema": TASK_STATUS_SCHEMA}},
                    }
                },
            }
        },
    },
}
