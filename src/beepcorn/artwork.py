# SPDX-License-Identifier: AGPL-3.0-only

from collections.abc import Buffer
from io import BytesIO
from struct import error as StructError

from PIL import Image, ImageOps

MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_IMAGE_PIXELS = 12_000_000
MAX_IMAGE_SIDE = 4096
_ALLOWED_FORMATS = ("PNG", "JPEG", "WEBP")


class ArtworkError(ValueError):
    """The image cannot be stored within the artwork constraints."""


class _BoundedOutput(BytesIO):
    def write(self, buffer: Buffer, /) -> int:
        if self.tell() + memoryview(buffer).nbytes > MAX_IMAGE_BYTES:
            raise ArtworkError("The normalised image exceeds the byte limit.")
        return super().write(buffer)


def normalize_artwork(content: bytes) -> bytes:
    """Decode a bounded still image and return an orientation-corrected PNG."""
    if not 0 < len(content) <= MAX_IMAGE_BYTES:
        raise ArtworkError("The image is empty or exceeds the byte limit.")

    try:
        with Image.open(BytesIO(content), formats=_ALLOWED_FORMATS) as image:
            width, height = image.size
            if (
                not 0 < width <= MAX_IMAGE_SIDE
                or not 0 < height <= MAX_IMAGE_SIDE
                or width * height > MAX_IMAGE_PIXELS
            ):
                raise ArtworkError("The image exceeds the decoded size limit.")
            if getattr(image, "is_animated", False):
                raise ArtworkError("Animated images are unsupported.")

            ImageOps.exif_transpose(image, in_place=True)
            mode = "RGBA" if image.has_transparency_data else "RGB"
            with image.convert(mode) as pixels, _BoundedOutput() as output:
                # Preserve pixels and alpha without keeping source metadata.
                pixels.info.clear()
                pixels.save(output, format="PNG")
                return output.getvalue()
    except ArtworkError:
        raise
    except (
        OSError,
        SyntaxError,
        ValueError,
        StructError,
        UserWarning,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ):
        raise ArtworkError("Use a valid PNG, JPEG or WebP still image.") from None
