import io
import logging
import os

from django.conf import settings
from PIL import Image, ImageOps, features

logger = logging.getLogger(__name__)

KNOWN_PHOTO_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif")

_FORMAT_SPECS = {
    "avif": ("AVIF", ".avif", "image/avif", "avif"),
    "webp": ("WEBP", ".webp", "image/webp", "webp"),
    "jpeg": ("JPEG", ".jpg", "image/jpeg", None),
}


def get_photos_dir(user):
    tmp_snapshots = settings.EVIDENCES_DIR
    photos_dir = os.path.join(tmp_snapshots, user, "photos")
    return photos_dir


def photo_exists(sha256, user):
    """Return True if a photo with this original hash is already stored."""
    photos_dir = get_photos_dir(user)
    return any(
        os.path.exists(os.path.join(photos_dir, f"{sha256}{ext}"))
        for ext in KNOWN_PHOTO_EXTENSIONS
    )


def _resolve_target_format(requested):
    fmt = (requested or "").strip().lower()
    if fmt == "jpg":
        fmt = "jpeg"
    if fmt in ("", "original", "none"):
        return None

    chain = {
        "avif": ("avif", "webp", "jpeg"),
        "webp": ("webp", "jpeg"),
        "jpeg": ("jpeg",),
    }.get(fmt, ("webp", "jpeg"))

    for candidate in chain:
        pil_format, ext, mime_type, feature_name = _FORMAT_SPECS[candidate]
        if feature_name is None or features.check(feature_name):
            return pil_format, ext, mime_type
    return _FORMAT_SPECS["jpeg"][:3]


def compress_photo(content, fallback_ext, fallback_mime):
    """Auto-orient, strip EXIF, resize and re-encode a photo for disk storage.

    Returns ``(bytes, extension, mime_type)``. Falls back to the original bytes
    when compression is disabled, the image is animated, or Pillow cannot read it.
    """
    requested = getattr(settings, "PHOTO_COMPRESSION_FORMAT", "webp")
    target = _resolve_target_format(requested)
    if target is None:
        return content, fallback_ext, fallback_mime

    max_dim = getattr(settings, "PHOTO_COMPRESSION_MAX_DIM", 1600)
    quality = getattr(settings, "PHOTO_COMPRESSION_QUALITY", 75)
    pil_format, ext, mime_type = target

    try:
        with Image.open(io.BytesIO(content)) as im:
            if getattr(im, "is_animated", False) and getattr(im, "n_frames", 1) > 1:
                return content, fallback_ext, fallback_mime

            im = ImageOps.exif_transpose(im)
            if pil_format == "JPEG":
                if im.mode not in ("RGB", "L"):
                    im = im.convert("RGB")
            elif im.mode not in ("RGB", "RGBA", "L"):
                im = im.convert("RGB")

            if max_dim and max_dim > 0:
                im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

            save_kwargs = {"quality": quality}
            if pil_format == "AVIF":
                save_kwargs["speed"] = 6
            elif pil_format == "WEBP":
                save_kwargs["method"] = 4
            elif pil_format == "JPEG":
                save_kwargs["optimize"] = True
                save_kwargs["progressive"] = True

            out = io.BytesIO()
            im.save(out, format=pil_format, **save_kwargs)
            return out.getvalue(), ext, mime_type
    except Exception:
        logger.warning("Photo compression failed; keeping original upload", exc_info=True)
        return content, fallback_ext, fallback_mime


def save_photo_in_disk(image_data, user):
    name = image_data.get("name")

    photos_dir = get_photos_dir(user)
    filename = os.path.join(photos_dir, name)

    if not os.path.exists(photos_dir):
        os.makedirs(photos_dir, exist_ok=True)

    with open(filename, 'wb') as image_file:
        image_file.write(image_data['content'])

    return filename
