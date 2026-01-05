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
            
            # 1. Hızlı kontrol: Zaten küçük mü?
            if target_path.exists() and target_path.stat().st_size <= MAX_BYTES:
                # Eğer hedef dosya zaten varsa ve boyutu uygunsa, yeniden işlemeye gerek yok
                # Ancak orijinal dosya farklıysa (örn png -> jpg) devam etmeli.
                if target_path.samefile(original_path):
                    return

            # 2. İlk deneme: Kalite 85
            rgb_image.save(target_path, format="JPEG", quality=85, optimize=True)
            if target_path.stat().st_size <= MAX_BYTES:
                if target_path != original_path:
                    original_path.unlink(missing_ok=True)
                print(f"Optimized {target_path} (Quality 85)")
                return

            # 3. Boyutlandırma (Eğer çok büyükse)
            width, height = rgb_image.size
            if width > 1600 or height > 1600:
                rgb_image.thumbnail((1600, 1600), Image.LANCZOS)
                rgb_image.save(target_path, format="JPEG", quality=80, optimize=True)
                if target_path.stat().st_size <= MAX_BYTES:
                    if target_path != original_path:
                        original_path.unlink(missing_ok=True)
                    print(f"Optimized {target_path} (Resized 1600px)")
                    return

            # 4. Kalite düşürme döngüsü (Hızlı adımlar)
            quality = 70
            while target_path.stat().st_size > MAX_BYTES and quality >= 30:
                rgb_image.save(target_path, format="JPEG", quality=quality, optimize=True)
                quality -= 10

            # 5. Son çare: Agresif boyutlandırma
            if target_path.stat().st_size > MAX_BYTES:
                rgb_image.thumbnail((1024, 1024), Image.LANCZOS)
                rgb_image.save(target_path, format="JPEG", quality=60, optimize=True)

            if target_path != original_path:
                original_path.unlink(missing_ok=True)
            print(f"Optimized {target_path} (Final size: {target_path.stat().st_size})")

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
