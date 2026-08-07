"""S3-compatible object storage client (works with RustFS, MinIO,
Cloudflare R2, Hetzner Object Storage, AWS S3, ...) via a configurable
boto3 endpoint.
"""

import logging
import os

import boto3
from botocore.client import Config as BotoConfig
from botocore.exceptions import ClientError

from app.config import config

logger = logging.getLogger(__name__)


def get_client():
    """Build a boto3 S3 client pointed at the configured endpoint.

    Credentials and endpoint come exclusively from environment-derived
    config (never from request input) and are never logged. Used for
    everything except presigning (see `get_public_client`).
    """
    return _build_client(config.S3_ENDPOINT_URL)


def get_public_client():
    """Build a boto3 S3 client pointed at the *public-facing* endpoint,
    used exclusively for `generate_presigned_url`.

    This must be a distinct client from `get_client()`: SigV4 presigning
    signs the request's Host header, so a URL signed against an
    internal-only hostname (e.g. Docker Compose's `rustfs:9000`) cannot be
    rewritten to a browser-reachable host afterwards without invalidating
    the signature. Falls back to S3_ENDPOINT_URL when
    S3_PUBLIC_ENDPOINT_URL isn't set (e.g. non-Docker setups where the
    worker and the browser reach S3 the same way).
    """
    return _build_client(config.S3_PUBLIC_ENDPOINT_URL or config.S3_ENDPOINT_URL)


def _build_client(endpoint_url: str):
    addressing_style = "path" if config.S3_USE_PATH_STYLE else "auto"
    return boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        aws_access_key_id=config.S3_ACCESS_KEY,
        aws_secret_access_key=config.S3_SECRET_KEY,
        region_name=config.S3_REGION,
        config=BotoConfig(s3={"addressing_style": addressing_style}),
    )


def ensure_bucket(client=None) -> None:
    """Create the configured bucket if it doesn't already exist. Idempotent."""
    client = client or get_client()
    try:
        client.head_bucket(Bucket=config.S3_BUCKET)
    except ClientError:
        try:
            client.create_bucket(Bucket=config.S3_BUCKET)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code not in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
                raise


def upload_file(local_path: str, object_key: str, client=None) -> None:
    """Upload a local file to the configured bucket under `object_key`."""
    client = client or get_client()
    ensure_bucket(client)
    client.upload_file(local_path, config.S3_BUCKET, object_key)


def generate_presigned_url(object_key: str, client=None, expires_in: int = None) -> str:
    """Return a time-limited GET URL for `object_key`, signed against the
    public-facing endpoint so the link resolves from the browser."""
    client = client or get_public_client()
    expires_in = expires_in or config.S3_PRESIGNED_URL_EXPIRY
    return client.generate_presigned_url(
        "get_object",
        Params={"Bucket": config.S3_BUCKET, "Key": object_key},
        ExpiresIn=expires_in,
    )


def build_object_key(task_id: str, filename: str) -> str:
    """Namespace uploaded objects by task id and keep only the basename of
    the local filename (defense in depth against path-like filenames)."""
    safe_name = os.path.basename(filename)
    return f"{task_id}/{safe_name}"
