#!/usr/bin/env python3
from pathlib import Path
from PIL import Image, UnidentifiedImageError
import sys

STATIC_DIR = Path("static")
MAX_BYTES = 295_000
JPEG_EXTS = {".jpg", ".jpeg"}


def normalize_path(path: Path) -> Path:
    """Ensure converted files live alongside the original entry in JPEG format."""
    if path.suffix.lower() in JPEG_EXTS:
        return path
    return path.with_suffix(".jpg")


def save_jpeg(image: Image.Image, target: Path, quality: int) -> bool:
    image.save(target, format="JPEG", quality=quality, optimize=True)
    return target.stat().st_size <= MAX_BYTES


def optimize_image(original_path: Path) -> None:
    target_path = normalize_path(original_path)
    try:
        with Image.open(original_path) as img:
            rgb_image = img.convert("RGB")
            quality = 85
            if target_path.exists() and target_path.samefile(original_path):
                pass
            rgb_image.save(target_path, format="JPEG", quality=quality, optimize=True)
            current_size = target_path.stat().st_size

            while current_size > MAX_BYTES and quality > 20:
                quality -= 5
                rgb_image.save(target_path, format="JPEG", quality=quality, optimize=True)
                current_size = target_path.stat().st_size

            if current_size > MAX_BYTES:
                print(f"Unable to reduce {target_path} below {MAX_BYTES} bytes (current: {current_size}).")
            if target_path != original_path:
                original_path.unlink(missing_ok=True)
            print(f"Optimized {target_path} ({current_size} bytes, quality={quality}).")
    except UnidentifiedImageError:
        print(f"Skipping {original_path}: not a supported image.")
    except Exception as exc:
        print(f"Failed to process {original_path}: {exc}")


def main():
    if not STATIC_DIR.exists():
        print(f"{STATIC_DIR} does not exist.")
        return
    for candidate in STATIC_DIR.iterdir():
        if candidate.is_file():
            optimize_image(candidate)


if __name__ == "__main__":
    main()
