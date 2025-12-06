import hashlib
import imghdr
import os


def _get_config():
    """Lazy import to avoid circular dependency"""
    from flask import current_app

    return current_app.config


def get_max_image_upload_mb():
    """Get MAX_IMAGE_UPLOAD_MB from config (single source of truth)"""
    config = _get_config()
    return config.get("MAX_IMAGE_UPLOAD_MB", 5)


def get_max_video_upload_mb():
    """Get MAX_VIDEO_UPLOAD_MB from config (single source of truth)"""
    config = _get_config()
    return config.get("MAX_VIDEO_UPLOAD_MB", 20)


def validate_file_size(file_storage, max_mb: int) -> tuple[bool, float]:
    """
    Ensure a FileStorage stream does not exceed the specified size.
    Returns (is_valid, size_mb).
    """
    stream = file_storage.stream
    current_pos = stream.tell()
    stream.seek(0, os.SEEK_END)
    size_bytes = stream.tell()
    stream.seek(0)
    # Restore original pointer so downstream code can read/save normally
    if current_pos:
        stream.seek(current_pos)

    size_mb = size_bytes / (1024 * 1024)
    return size_mb <= max_mb, size_mb


def is_valid_image_file(file_storage) -> bool:
    """
    Verify the uploaded file's magic bytes represent a real image.
    Prevents disguised binaries with image extensions.
    Uses ALLOWED_IMAGE_EXTENSIONS from config as single source of truth.
    """
    stream = file_storage.stream
    current_pos = stream.tell()
    stream.seek(0)
    header = stream.read(512)
    stream.seek(0)
    if current_pos:
        stream.seek(current_pos)

    image_type = imghdr.what(None, header)
    if not image_type:
        return False

    # Normalize image type to match extension names (imghdr returns 'jpeg', config has 'jpg')
    type_mapping = {"jpeg": "jpg"}
    normalized_type = type_mapping.get(image_type, image_type)

    config = _get_config()
    allowed_types = config.get(
        "ALLOWED_IMAGE_EXTENSIONS", {"png", "jpg", "jpeg", "gif", "webp"}
    )
    return normalized_type in allowed_types or image_type in allowed_types


def is_valid_video_file(file_storage) -> bool:
    """
    Verify the uploaded file's magic bytes represent a real video.
    Prevents disguised binaries with video extensions.
    Uses ALLOWED_VIDEO_EXTENSIONS from config as single source of truth.
    """
    stream = file_storage.stream
    current_pos = stream.tell()
    stream.seek(0)
    header = stream.read(32)  # Read more bytes for better video signature detection
    stream.seek(0)
    if current_pos:
        stream.seek(current_pos)

    if len(header) < 8:
        return False

    # MP4: ftyp box starts at offset 4
    if len(header) >= 12 and header[4:8] == b"ftyp":
        # Check brand identifier in bytes 8-12 or further
        brands = header[8:16]
        if (
            b"mp4" in brands
            or b"iso2" in brands
            or b"avc1" in brands
            or b"isom" in brands
        ):
            return True
        # MOV (QuickTime) also uses ftyp with 'qt  ' brand
        if b"qt  " in brands:
            return True

    # AVI: RIFF...AVI
    if header[:4] == b"RIFF" and len(header) >= 12 and header[8:12] == b"AVI ":
        return True

    # WebM: Starts with 1a 45 df a3
    if header[:4] == b"\x1a\x45\xdf\xa3":
        return True

    # If no known video signature found, reject to be safe
    return False


def compute_file_sha256(file_path: str, chunk_size: int = 65536) -> str:
    """Return the SHA-256 hex digest for a file on disk."""
    hasher = hashlib.sha256()
    with open(file_path, "rb") as file_handle:
        for chunk in iter(lambda: file_handle.read(chunk_size), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def validate_url_path_length(url_path: str, max_length: int = None) -> tuple[bool, int]:
    """
    Validate that a URL path fits within the database column constraint.
    Database columns (image_url, video_url, profile_picture) are String(255).

    Args:
        url_path: The URL path to validate (e.g., '/static/uploads/images/abc123.jpg')
        max_length: Maximum allowed length (defaults to config MAX_URL_PATH_LENGTH or 255)

    Returns:
        tuple: (is_valid, actual_length)
    """
    if max_length is None:
        config = _get_config()
        max_length = config.get("MAX_URL_PATH_LENGTH", 255)

    actual_length = len(url_path)
    return actual_length <= max_length, actual_length
