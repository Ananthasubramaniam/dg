import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile

from app.core.config import settings


ALLOWED_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}


async def save_product_image(file: UploadFile) -> tuple[str, str]:
    content_type = (file.content_type or "").lower()
    if content_type not in ALLOWED_TYPES:
        raise HTTPException(status_code=415, detail="Only JPEG, PNG, WebP, or GIF images are allowed")

    data = await file.read()
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"Image is too large. Maximum size is {settings.max_upload_bytes // (1024 * 1024)} MB",
        )
    if not data:
        raise HTTPException(status_code=400, detail="Empty image upload")

    suffix = ALLOWED_TYPES[content_type]
    name = f"{uuid.uuid4().hex}{suffix}"
    target = Path(settings.media_dir) / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return f"{settings.media_url_prefix}/{name}", name
