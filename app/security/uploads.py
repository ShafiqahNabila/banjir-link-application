"""Safe handling of uploaded photos.

Every photo is:
1. size-checked (max 5 MB),
2. opened with Pillow to prove it is a real JPEG / PNG / WEBP image
   (a renamed .exe or a broken file fails here),
3. re-saved as a fresh JPEG, which strips hidden data such as GPS/EXIF
   and anything else embedded in the original file,
4. fingerprinted (dHash) so we can spot the same photo being reused.
"""
import io
from dataclasses import dataclass

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES = 5 * 1024 * 1024          # 5 MB
MAX_PIXELS = 40_000_000              # protects against "decompression bomb" images
MAX_SIDE_AFTER_RESIZE = 1600         # px
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}

Image.MAX_IMAGE_PIXELS = MAX_PIXELS


class PhotoError(ValueError):
    """Raised with a user-friendly message when a photo is not acceptable."""


@dataclass
class CleanPhoto:
    data: bytes          # cleaned JPEG bytes, ready to store
    photo_hash: str      # 16-character hex fingerprint
    width: int
    height: int


def difference_hash(image: Image.Image) -> str:
    """64-bit perceptual hash. Resized or re-compressed copies of the same
    photo usually give the same (or very close) value."""
    small = image.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    pixels = small.tobytes()  # one byte per pixel in greyscale ("L") mode
    bits = 0
    for row in range(8):
        for col in range(8):
            left = pixels[row * 9 + col]
            right = pixels[row * 9 + col + 1]
            bits = (bits << 1) | (1 if left > right else 0)
    return f"{bits:016x}"


def hamming_distance(hash_a: str, hash_b: str) -> int:
    """How many of the 64 bits differ. 0-5 usually means 'same photo'."""
    return bin(int(hash_a, 16) ^ int(hash_b, 16)).count("1")


def clean_photo(raw: bytes) -> CleanPhoto:
    if not raw:
        raise PhotoError("The photo is empty.")
    if len(raw) > MAX_BYTES:
        raise PhotoError("Photo is too large. Maximum size is 5 MB.")

    try:
        # verify() checks the file structure without decoding everything
        with Image.open(io.BytesIO(raw)) as probe:
            if probe.format not in ALLOWED_FORMATS:
                raise PhotoError("Only JPG, PNG or WEBP photos are allowed.")
            probe.verify()

        # verify() leaves the image unusable, so open it again to read pixels
        with Image.open(io.BytesIO(raw)) as image:
            image = ImageOps.exif_transpose(image)   # keep phone photos the right way up
            image = image.convert("RGB")
            image.thumbnail((MAX_SIDE_AFTER_RESIZE, MAX_SIDE_AFTER_RESIZE))
            photo_hash = difference_hash(image)

            output = io.BytesIO()
            image.save(output, format="JPEG", quality=85, optimize=False)  # no EXIF copied
            return CleanPhoto(output.getvalue(), photo_hash, image.width, image.height)

    except PhotoError:
        raise
    except Image.DecompressionBombError:
        raise PhotoError("Photo dimensions are too large.")
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
        raise PhotoError("This file is not a valid image or is damaged.")
