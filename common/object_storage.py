import contextlib
import os
import tempfile
from dataclasses import dataclass
from datetime import timedelta
from typing import BinaryIO, Dict, Generator, Optional, Tuple
from urllib.parse import urlparse

from minio import Minio
from minio.error import S3Error
from django.conf import settings


class ObjectStorageError(RuntimeError):
    pass


def _bool_env_fallback(value, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).lower() in {"1", "true", "yes", "y", "on"}


@dataclass(frozen=True)
class ObjectInfo:
    key: str
    content_length: Optional[int] = None
    content_type: Optional[str] = None
    etag: Optional[str] = None


class ObjectStorage:
    """Small MinIO object storage wrapper.

    Uses a single bucket configured via Django settings.

    Important: This is intentionally minimal and avoids Django storages.
    """

    def __init__(
        self,
        *,
        bucket: str,
        endpoint_url: Optional[str] = None,
        region_name: Optional[str] = None,
        access_key_id: Optional[str] = None,
        secret_access_key: Optional[str] = None,
        use_ssl: bool = True,
        verify_ssl: bool = True,
        addressing_style: str = "path",
        key_prefix: str = "",
    ):
        self.bucket = bucket
        self.endpoint_url = endpoint_url
        self.region_name = region_name
        self.access_key_id = access_key_id
        self.secret_access_key = secret_access_key
        self.use_ssl = use_ssl
        self.verify_ssl = verify_ssl
        self.addressing_style = addressing_style
        self.key_prefix = key_prefix.strip("/")

        if not self.endpoint_url:
            raise ObjectStorageError("OBJECT_STORAGE_ENDPOINT_URL is not configured")

        parsed = urlparse(self.endpoint_url)
        if not parsed.scheme or not parsed.netloc:
            raise ObjectStorageError("OBJECT_STORAGE_ENDPOINT_URL must include scheme and host, e.g. http://minio:9000")

        secure = parsed.scheme == "https" or bool(self.use_ssl)
        self._client = Minio(
            parsed.netloc,
            access_key=self.access_key_id,
            secret_key=self.secret_access_key,
            secure=secure,
        )

    def normalize_key(self, key: str) -> str:
        key = (key or "").lstrip("/")
        if ".." in key.split("/"):
            raise ObjectStorageError("Invalid object key")
        if self.key_prefix:
            return f"{self.key_prefix}/{key}" if key else self.key_prefix
        return key

    def head(self, key: str) -> ObjectInfo:
        key_n = self.normalize_key(key)
        try:
            stat = self._client.stat_object(self.bucket, key_n)
        except S3Error as e:
            if e.code in {"NoSuchKey", "NotFound"}:
                raise FileNotFoundError(key) from e
            if e.code in {"NoSuchBucket"}:
                raise ObjectStorageError(f"Bucket '{self.bucket}' does not exist") from e
            raise ObjectStorageError(str(e)) from e
        return ObjectInfo(
            key=key,
            content_length=getattr(stat, "size", None),
            content_type=getattr(stat, "content_type", None),
            etag=getattr(stat, "etag", None),
        )

    def ensure_bucket_exists(self) -> None:
        """Ensure the configured bucket exists.

        This is primarily to support local/dev MinIO deployments where the
        bucket may not exist yet. The operation is idempotent.
        """
        try:
            if self._client.bucket_exists(self.bucket):
                return
        except S3Error as e:
            raise ObjectStorageError(str(e)) from e

        try:
            # Region is optional on MinIO; keep it only if explicitly configured.
            if self.region_name:
                self._client.make_bucket(self.bucket, location=str(self.region_name))
            else:
                self._client.make_bucket(self.bucket)
        except S3Error as e:
            # Already exists (race) is fine.
            if e.code not in {"BucketAlreadyOwnedByYou", "BucketAlreadyExists"}:
                raise ObjectStorageError(str(e)) from e

    def exists(self, key: str) -> bool:
        try:
            self.head(key)
            return True
        except FileNotFoundError:
            return False

    def get(self, key: str) -> Tuple[BinaryIO, ObjectInfo]:
        key_n = self.normalize_key(key)
        try:
            resp = self._client.get_object(self.bucket, key_n)
        except S3Error as e:
            if e.code in {"NoSuchKey", "NotFound"}:
                raise FileNotFoundError(key) from e
            raise ObjectStorageError(str(e)) from e

        # Best-effort metadata; stat_object gives stable size/type/etag.
        try:
            info = self.head(key)
        except Exception:
            info = ObjectInfo(key=key)
        return resp, info

    def iter_bytes(self, key: str, *, chunk_size: int = 1024 * 1024) -> Generator[bytes, None, None]:
        body, _ = self.get(key)
        try:
            while True:
                chunk = body.read(chunk_size)
                if not chunk:
                    break
                yield chunk
        finally:
            with contextlib.suppress(Exception):
                body.close()

    def upload_file(
        self,
        local_path: str,
        *,
        key: str,
        content_type: Optional[str] = None,
        metadata: Optional[Dict[str, str]] = None,
    ) -> ObjectInfo:
        key_n = self.normalize_key(key)
        extra = {}
        if content_type:
            extra["ContentType"] = content_type
        if metadata:
            extra["Metadata"] = {str(k): str(v) for k, v in metadata.items()}

        # Create bucket lazily on first upload.
        self.ensure_bucket_exists()
        try:
            self._client.fput_object(
                self.bucket,
                key_n,
                local_path,
                content_type=content_type,
                metadata=extra.get("Metadata"),
            )
        except S3Error as e:
            raise ObjectStorageError(str(e)) from e

        return self.head(key)

    def upload_fileobj(
        self,
        fileobj: BinaryIO,
        *,
        key: str,
        content_type: Optional[str] = None,
        metadata: Optional[Dict[str, str]] = None,
    ) -> ObjectInfo:
        key_n = self.normalize_key(key)
        extra = {}
        if content_type:
            extra["ContentType"] = content_type
        if metadata:
            extra["Metadata"] = {str(k): str(v) for k, v in metadata.items()}

        self.ensure_bucket_exists()
        try:
            # length=-1 enables streaming upload with multipart.
            self._client.put_object(
                self.bucket,
                key_n,
                fileobj,
                length=-1,
                part_size=10 * 1024 * 1024,
                content_type=content_type,
                metadata=extra.get("Metadata"),
            )
        except S3Error as e:
            raise ObjectStorageError(str(e)) from e

        return self.head(key)

    def delete(self, key: str) -> None:
        key_n = self.normalize_key(key)
        try:
            self._client.remove_object(self.bucket, key_n)
        except S3Error as e:
            raise ObjectStorageError(str(e)) from e

    def list_keys(self, prefix: str) -> Generator[str, None, None]:
        prefix_n = self.normalize_key(prefix)
        for obj in self._client.list_objects(self.bucket, prefix=prefix_n, recursive=True):
            key_n = getattr(obj, "object_name", None)
            if not key_n:
                continue
            if self.key_prefix and key_n.startswith(self.key_prefix + "/"):
                yield key_n[len(self.key_prefix) + 1 :]
            else:
                yield key_n

    def presign_get(self, key: str, *, expires_seconds: int = 600) -> str:
        key_n = self.normalize_key(key)
        try:
            return self._client.presigned_get_object(
                self.bucket,
                key_n,
                expires=timedelta(seconds=int(expires_seconds)),
            )
        except S3Error as e:
            raise ObjectStorageError(str(e)) from e


_storage_singleton: Optional[ObjectStorage] = None


def get_object_storage() -> ObjectStorage:
    global _storage_singleton
    if _storage_singleton is not None:
        return _storage_singleton

    bucket = getattr(settings, "OBJECT_STORAGE_BUCKET", None) or os.environ.get("OBJECT_STORAGE_BUCKET")
    if not bucket:
        raise ObjectStorageError("OBJECT_STORAGE_BUCKET is not configured")

    endpoint_url = getattr(settings, "OBJECT_STORAGE_ENDPOINT_URL", None)
    region_name = getattr(settings, "OBJECT_STORAGE_REGION", None)
    access_key_id = getattr(settings, "OBJECT_STORAGE_ACCESS_KEY_ID", None)
    secret_access_key = getattr(settings, "OBJECT_STORAGE_SECRET_ACCESS_KEY", None)
    use_ssl = _bool_env_fallback(getattr(settings, "OBJECT_STORAGE_USE_SSL", None), True)
    verify_ssl = _bool_env_fallback(getattr(settings, "OBJECT_STORAGE_VERIFY_SSL", None), True)
    addressing_style = getattr(settings, "OBJECT_STORAGE_ADDRESSING_STYLE", "path")
    key_prefix = getattr(settings, "OBJECT_STORAGE_KEY_PREFIX", "")

    _storage_singleton = ObjectStorage(
        bucket=bucket,
        endpoint_url=endpoint_url,
        region_name=region_name,
        access_key_id=access_key_id,
        secret_access_key=secret_access_key,
        use_ssl=use_ssl,
        verify_ssl=verify_ssl,
        addressing_style=addressing_style,
        key_prefix=key_prefix,
    )

    # MinIO starts with no buckets; ensure it exists on first use.
    _storage_singleton.ensure_bucket_exists()
    return _storage_singleton


@contextlib.contextmanager
def download_to_tempfile(key: str, *, suffix: str = "") -> Generator[str, None, None]:
    """Download an object to a temp file and return the local path."""
    storage = get_object_storage()
    fd, temp_path = tempfile.mkstemp(prefix="tf_obj_", suffix=suffix)
    os.close(fd)
    try:
        key_n = storage.normalize_key(key)
        storage._client.fget_object(storage.bucket, key_n, temp_path)
        yield temp_path
    finally:
        with contextlib.suppress(Exception):
            os.remove(temp_path)
