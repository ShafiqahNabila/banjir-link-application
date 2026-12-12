"""Tests for photo upload checks (no Supabase needed)."""
import io

import pytest
from PIL import Image, ImageFilter

from app.security.uploads import PhotoError, clean_photo, hamming_distance


def _photo(fmt="JPEG", size=(1200, 900), seed=1):
    import random
    random.seed(seed)
    small = Image.new("RGB", (48, 36))
    small.putdata([(random.randint(0, 255),) * 3 for _ in range(48 * 36)])
    img = small.resize(size).filter(ImageFilter.GaussianBlur(10))
    buf = io.BytesIO()
    img.save(buf, fmt)
    return buf.getvalue()


def test_real_photo_is_accepted_and_resized():
    clean = clean_photo(_photo(size=(3000, 2000)))
    assert max(clean.width, clean.height) <= 1600
    assert clean.data[:3] == b"\xff\xd8\xff"  # saved as JPEG
    assert len(clean.photo_hash) == 16


def test_png_and_webp_accepted():
    clean_photo(_photo("PNG"))
    clean_photo(_photo("WEBP"))


def test_fake_image_rejected():
    with pytest.raises(PhotoError):
        clean_photo(b"MZ\x90\x00 this is really an exe file")


def test_damaged_image_rejected():
    with pytest.raises(PhotoError):
        clean_photo(_photo()[:300])


def test_gif_rejected():
    buf = io.BytesIO()
    Image.new("RGB", (100, 100)).save(buf, "GIF")
    with pytest.raises(PhotoError, match="JPG, PNG or WEBP"):
        clean_photo(buf.getvalue())


def test_oversized_file_rejected():
    with pytest.raises(PhotoError, match="5 MB"):
        clean_photo(b"\xff" * (5 * 1024 * 1024 + 1))


def test_same_photo_resized_gets_same_fingerprint():
    original = clean_photo(_photo(size=(1600, 1200)))
    smaller_copy = clean_photo(_photo(size=(640, 480)))
    different = clean_photo(_photo(seed=99))
    assert hamming_distance(original.photo_hash, smaller_copy.photo_hash) <= 5
    assert hamming_distance(original.photo_hash, different.photo_hash) > 10


def test_location_metadata_removed():
    img = Image.new("RGB", (200, 200))
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"  # camera make tag
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif)
    assert b"PhoneMaker" in buf.getvalue()
    assert b"PhoneMaker" not in clean_photo(buf.getvalue()).data
