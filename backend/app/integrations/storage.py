"""S3-compatible object storage (MinIO locally, AWS S3 / GCS-interop in production).

Why object storage: uploaded files can be hundreds of MB. Keeping them out of
PostgreSQL keeps the database small, backups fast, and lets the browser upload
directly to storage with a presigned URL (the API never proxies file bytes).

Key layout (tenant first, so a bucket policy or lifecycle rule can target one
tenant and so keys from different tenants can never collide)::

    tenants/{tenant_id}/documents/{document_id}/original/{safe_filename}
    tenants/{tenant_id}/documents/{document_id}/v{version}/extracted.json
    tenants/{tenant_id}/documents/{document_id}/v{version}/embeddings.npy

boto3 is synchronous; async callers use the ``a*`` wrappers, which run the
blocking call in a worker thread so the event loop is never blocked.
"""

import asyncio
import io
import logging
import re
import uuid
from dataclasses import dataclass

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from app.core.config import settings

logger = logging.getLogger(__name__)

_UNSAFE = re.compile(r"[^\w.\-]+", re.UNICODE)


def safe_filename(name: str) -> str:
    """Make a filename safe for an object key while keeping non-Latin letters.

    ``"../../etc/passwd"`` -> ``"etc_passwd"``; ``"रिपोर्ट 2024.pdf"`` keeps its
    Devanagari letters (``\\w`` is Unicode-aware) so multilingual names survive.
    """
    base = name.replace("\\", "/").split("/")[-1]
    cleaned = _UNSAFE.sub("_", base).strip("._") or "file"
    return cleaned[:150]


def original_key(tenant_id: uuid.UUID, document_id: uuid.UUID, filename: str) -> str:
    return f"tenants/{tenant_id}/documents/{document_id}/original/{safe_filename(filename)}"


def artifact_key(tenant_id: uuid.UUID, document_id: uuid.UUID, version: int, name: str) -> str:
    return f"tenants/{tenant_id}/documents/{document_id}/v{version}/{name}"


@dataclass(frozen=True)
class ObjectInfo:
    """Metadata returned by ``HEAD`` on an object."""

    size: int
    content_type: str | None
    etag: str | None


class ObjectStorage:
    """Thin wrapper around a boto3 S3 client.

    Two clients are kept: ``_client`` talks to the internal endpoint (inside
    Docker: ``http://minio:9000``) and ``_presign_client`` signs URLs for the
    public endpoint the browser can reach (``http://localhost:9000``). The
    signature covers the host, so it must be signed for the public host.
    """

    def __init__(self) -> None:
        cfg = Config(
            signature_version="s3v4",
            retries={"max_attempts": 3, "mode": "standard"},
            connect_timeout=5,
            read_timeout=60,
            s3={"addressing_style": "path"},
        )
        common = {
            "aws_access_key_id": settings.S3_ACCESS_KEY,
            "aws_secret_access_key": settings.S3_SECRET_KEY,
            "region_name": settings.S3_REGION,
            "config": cfg,
        }
        self.bucket = settings.S3_BUCKET
        self._client = boto3.client("s3", endpoint_url=settings.S3_ENDPOINT_URL, **common)
        self._presign_client = boto3.client("s3", endpoint_url=settings.S3_PUBLIC_ENDPOINT_URL, **common)

    # ------------------------------------------------------------------ sync
    def ensure_bucket(self) -> None:
        """Create the bucket if missing and apply CORS for browser uploads. Idempotent."""
        try:
            self._client.head_bucket(Bucket=self.bucket)
        except ClientError:
            self._client.create_bucket(Bucket=self.bucket)
            logger.info("Created bucket", extra={"bucket": self.bucket})
        try:
            self._put_cors()
        except ClientError as exc:
            # MinIO configures CORS server-wide (MINIO_API_CORS_ALLOW_ORIGIN) and
            # answers NotImplemented here; AWS S3 / other providers accept it.
            if exc.response.get("Error", {}).get("Code") != "NotImplemented":
                raise

    def _put_cors(self) -> None:
        self._client.put_bucket_cors(
            Bucket=self.bucket,
            CORSConfiguration={
                "CORSRules": [
                    {
                        "AllowedOrigins": settings.cors_origins_list or ["http://localhost:5173"],
                        "AllowedMethods": ["PUT", "GET", "HEAD"],
                        "AllowedHeaders": ["*"],
                        "ExposeHeaders": ["ETag"],
                        "MaxAgeSeconds": 3000,
                    }
                ]
            },
        )

    def presign_put(self, key: str, content_type: str, expires: int | None = None) -> str:
        """Return a URL that lets the holder PUT exactly this key for ``expires`` seconds.

        The content type is part of the signature, so the browser must send the
        same ``Content-Type`` header. No network I/O: signing is local.
        """
        return self._presign_client.generate_presigned_url(
            "put_object",
            Params={"Bucket": self.bucket, "Key": key, "ContentType": content_type},
            ExpiresIn=expires or settings.PRESIGNED_URL_TTL_SECONDS,
            HttpMethod="PUT",
        )

    def presign_get(self, key: str, filename: str, expires: int = 300) -> str:
        """Short-lived download URL (forces download, never inline rendering)."""
        return self._presign_client.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": self.bucket,
                "Key": key,
                "ResponseContentDisposition": f'attachment; filename="{safe_filename(filename)}"',
            },
            ExpiresIn=expires,
        )

    def head(self, key: str) -> ObjectInfo | None:
        """Object metadata, or ``None`` if it doesn't exist."""
        try:
            r = self._client.head_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
                return None
            raise
        return ObjectInfo(size=r["ContentLength"], content_type=r.get("ContentType"), etag=r.get("ETag"))

    def read_range(self, key: str, start: int, end: int) -> bytes:
        """Read bytes ``[start, end]`` (inclusive) - used to sniff magic bytes."""
        r = self._client.get_object(Bucket=self.bucket, Key=key, Range=f"bytes={start}-{end}")
        return r["Body"].read()

    def get_bytes(self, key: str) -> bytes:
        return self._client.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def download_to(self, key: str, path: str) -> None:
        """Stream an object to a local file (workers; avoids holding it in memory)."""
        self._client.download_file(self.bucket, key, path)

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        """Write an object. Overwriting the same key is idempotent."""
        self._client.upload_fileobj(
            io.BytesIO(data), self.bucket, key, ExtraArgs={"ContentType": content_type}
        )

    def delete_prefix(self, prefix: str) -> int:
        """Delete every object under ``prefix``. Idempotent; returns count deleted."""
        deleted = 0
        paginator = self._client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
            keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
            if keys:
                self._client.delete_objects(Bucket=self.bucket, Delete={"Objects": keys, "Quiet": True})
                deleted += len(keys)
        return deleted

    def ping(self) -> bool:
        self._client.head_bucket(Bucket=self.bucket)
        return True

    # ----------------------------------------------------------------- async
    async def ahead(self, key: str) -> ObjectInfo | None:
        return await asyncio.to_thread(self.head, key)

    async def aread_range(self, key: str, start: int, end: int) -> bytes:
        return await asyncio.to_thread(self.read_range, key, start, end)

    async def adelete_prefix(self, prefix: str) -> int:
        return await asyncio.to_thread(self.delete_prefix, prefix)

    async def aping(self) -> bool:
        return await asyncio.to_thread(self.ping)
