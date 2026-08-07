FROM python:3.12-slim

# ffmpeg is required by yt-dlp for merging separate audio/video streams
# and for most post-processing (remuxing, format conversion).
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN useradd --create-home appuser \
    && mkdir -p /data/downloads \
    && chown -R appuser:appuser /app /data
USER appuser

ENV PYTHONUNBUFFERED=1

EXPOSE 8000

# Default command runs the API; docker-compose overrides this for the
# worker service to run `celery -A app.celery_app.celery_app worker`.
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--worker-class", "gthread", "--threads", "8", "--workers", "2", "--timeout", "120", "wsgi:app"]
