from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException

from app.constants import VIDEO_EXTENSIONS
from app.enums import StorageUploadIntent


def safe_filename(filename: str) -> str:
    return filename.replace("/", "_").replace("\\", "_")


def day_parts(day_timestamp: int) -> tuple[str, str, str]:
    dt = datetime.fromtimestamp(day_timestamp, tz=UTC)
    return (dt.strftime("%Y"), dt.strftime("%m"), dt.strftime("%d"))


def build_object_key(user_id: UUID, body: dict[str, Any]) -> str:
    safe_name = safe_filename(body["filename"])
    asset_id = uuid4().hex

    if body["intent"] == StorageUploadIntent.AVATAR:
        return f"users/{user_id}/avatars/{asset_id}_{safe_name}"

    if body["intent"] in (StorageUploadIntent.DAY_MAIN, StorageUploadIntent.DAY_IMAGE):
        if body.get("day_timestamp") is None:
            raise HTTPException(400, "dayTimestamp is required")
        yyyy, mm, dd = day_parts(body["day_timestamp"])
        kind = "main" if body["intent"] == StorageUploadIntent.DAY_MAIN else "images"
        return f"users/{user_id}/calendar/days/{yyyy}/{mm}/{dd}/{kind}/{asset_id}_{safe_name}"

    if body["intent"] == StorageUploadIntent.MONTH_IMAGE:
        if body.get("year") is None or body.get("month") is None:
            raise HTTPException(400, "year and month are required")
        yyyy = str(body["year"])
        mm = str(body["month"]).zfill(2)
        return f"users/{user_id}/calendar/months/{yyyy}/{mm}/{asset_id}_{safe_name}"

    if body["intent"] == StorageUploadIntent.WORKSPACE_ASSET:
        if not body.get("workspace_page_key"):
            raise HTTPException(400, "workspacePageKey is required")
        return (
            f"users/{user_id}/workspace/pages/{body['workspace_page_key']}/{asset_id}_{safe_name}"
        )

    raise HTTPException(400, "Invalid upload intent")


def validate_content_type(intent: StorageUploadIntent, content_type: str) -> None:
    if not content_type:
        raise HTTPException(400, "contentType is required")

    if intent == StorageUploadIntent.AVATAR:
        if not content_type.startswith("image/"):
            raise HTTPException(400, "Only image uploads are allowed for this intent")
        return

    if intent in (StorageUploadIntent.DAY_MAIN, StorageUploadIntent.DAY_IMAGE):
        if (
            content_type.startswith("image/")
            or content_type.startswith("video/")
            or content_type.startswith("audio/")
        ):
            return
        raise HTTPException(400, "Only image/video/audio uploads are allowed for days")

    if intent == StorageUploadIntent.MONTH_IMAGE:
        if content_type.startswith("image/") or content_type.startswith("video/"):
            return
        raise HTTPException(400, "Only image/video uploads are allowed for this intent")

    if intent == StorageUploadIntent.WORKSPACE_ASSET:
        if content_type.startswith("image/") or content_type.startswith("video/"):
            return
        raise HTTPException(400, "Only image/video uploads are allowed for workspace background")


def owns_key(user_id: UUID, object_key: str) -> bool:
    return object_key.startswith(f"users/{user_id}/")


def ensure_owned_keys(user_id: UUID, object_keys: Iterable[str]) -> None:
    if not all(owns_key(user_id, key) for key in object_keys):
        raise HTTPException(403, "Access denied")


def is_video_key(object_key: str) -> bool:
    return object_key.lower().endswith(VIDEO_EXTENSIONS)


def as_key_set(value: str | list[str] | None) -> set[str]:
    """Normalize a stored key field — scalar, list or unset — to a set."""
    if not value:
        return set()
    if isinstance(value, str):
        return {value}
    return {key for key in value if key}


def orphaned_keys(
    before: str | list[str] | None,
    after: str | list[str] | None,
) -> set[str]:
    """Keys that an update left unreferenced.

    Pass every field that can hold the same key — a day's `main_image` and
    `images` can point at one object, so differencing them separately would
    delete something still in use.
    """
    return as_key_set(before) - as_key_set(after)
