import hashlib
from io import BytesIO
from pathlib import PurePosixPath

from django.core.files.base import ContentFile
from PIL import Image, ImageOps


OPTIMIZED_IMAGE_PREFIXES = (
    "catalog/",
    "site-content/",
    "site-pages/",
    "calculator-products/",
    "calculator-options/",
    "site-settings/favicon/",
)
MAX_IMAGE_DIMENSION = 1600
MIN_IMAGE_SIZE_BYTES = 300 * 1024


def optimize_image(name, content):
    path = PurePosixPath(name)
    if (
        not name.startswith(OPTIMIZED_IMAGE_PREFIXES)
        or path.suffix.lower() == ".webp"
    ):
        return None

    original_size = getattr(content, "size", None)
    output = BytesIO()
    content.seek(0)
    with Image.open(content) as source:
        needs_resize = max(source.size) > MAX_IMAGE_DIMENSION
        needs_compression = (
            original_size is None or original_size > MIN_IMAGE_SIZE_BYTES
        )
        if getattr(source, "n_frames", 1) == 1 and (
            needs_resize or needs_compression
        ):
            image = ImageOps.exif_transpose(source)
            has_alpha = "A" in image.getbands() or "transparency" in image.info
            image = image.convert("RGBA" if has_alpha else "RGB")
            image.thumbnail(
                (MAX_IMAGE_DIMENSION, MAX_IMAGE_DIMENSION),
                Image.Resampling.LANCZOS,
            )
            image.save(output, format="WEBP", quality=82, method=6)

    content.seek(0)
    optimized_content = output.getvalue()
    if not optimized_content or (
        original_size is not None and len(optimized_content) >= original_size
    ):
        return None

    digest = hashlib.sha256(optimized_content).hexdigest()[:12]
    optimized_name = path.with_name(
        f"{path.stem}.optimized-{digest}.webp"
    )
    return str(optimized_name), ContentFile(optimized_content)
