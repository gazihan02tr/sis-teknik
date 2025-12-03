#!/usr/bin/env python3
"""
Cron helper that ensures Philips montaj uploads are stored as optimized JPEGs.

For each montaj entry whose recorded brand contains "PHILIPS", this script
scans every path listed under `montaj_images`, converts the file to
JPEG (if needed), enforces the 170 KB bound, and rewrites the corresponding
database array so that Philips entries only reference the processed files.
"""

from pathlib import Path
import logging

from PIL import Image

from app import (
    IMAGE_DIR,
    PHILIPS_IMAGE_TARGET_BYTES,
    _ensure_under_limit,
    get_local_now,
    montaj_entries,
)


def convert_image(source_path: Path, rel_path: Path, target_bytes: int) -> Path:
    if not source_path.exists():
        raise FileNotFoundError(source_path)

    with Image.open(source_path) as img:
        payload = _ensure_under_limit(img, target_bytes=target_bytes)

    target_rel = rel_path.with_suffix(".jpg")
    target_path = IMAGE_DIR / target_rel
    # Ensure parent directory exists
    target_path.parent.mkdir(parents=True, exist_ok=True)
    with open(target_path, "wb") as handler:
        handler.write(payload)

    return target_path


def normalize_path(path_str: str) -> Path:
    cleaned = Path(path_str)
    return IMAGE_DIR / cleaned


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    total_entries = 0
    processed_images = 0

    cursor = montaj_entries.find({"brand_model": {"$regex": "PHILIPS", "$options": "i"}})
    for entry in cursor:
        total_entries += 1
        images = entry.get("montaj_images", []) or []
        updated_images = []
        changed = False
        for rel_path in images:
            rel_path = Path(rel_path)
            source_path = normalize_path(str(rel_path))
            try:
                target = convert_image(source_path, rel_path, PHILIPS_IMAGE_TARGET_BYTES)
                updated_images.append(str(target.relative_to(IMAGE_DIR)).replace("\\", "/"))
                if str(target) != str(source_path):
                    changed = True
                processed_images += 1
            except FileNotFoundError:
                logging.warning("Dosya bulunamadı: %s", source_path)
                updated_images.append(rel_path)
            except Exception as exc:
                logging.exception("Resim dönüştürme hatası (%s): %s", rel_path, exc)
                updated_images.append(rel_path)
        if changed:
            montaj_entries.update_one(
                {"_id": entry["_id"]},
                {
                    "$set": {
                        "montaj_images": updated_images,
                        "philips_optimized_at": get_local_now(),
                    }
                },
            )

    logging.info(
        "Philips cron tamamlandı: %s montaj girdisi (%s resim) işlendi.",
        total_entries,
        processed_images,
    )


if __name__ == "__main__":
    main()
