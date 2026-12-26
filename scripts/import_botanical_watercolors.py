"""Validate and optionally import the approved watercolor plant image set.

Default mode is a read-only dry run. Use ``--apply`` only after the complete
generated set has been reviewed. Existing image files are never overwritten.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import re
import sys
import uuid

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
PLANTS_PATH = ROOT / "content" / "plants.json"
GENERATED_DIR = ROOT / ".cache" / "qwen-image-botanical-watercolor"
CABBAGE_SOURCE = ROOT / "deliverables" / "ui-redesign" / "candidates" / "cabbage-e-watercolor-botanical.png"
IMAGE_ROOT = ROOT / "frontend" / "public" / "images"
OUTPUT_DIR = IMAGE_ROOT / "holiday-watercolor"
BACKUP_DIR = ROOT / "deliverables" / "ui-redesign"


@dataclass(frozen=True)
class Asset:
    plant_id: str
    source: Path
    png_size: int
    webp_data: bytes


def load_plants(path: Path = PLANTS_PATH) -> tuple[bytes, list[dict[str, object]]]:
    raw = path.read_bytes()
    plants = json.loads(raw.decode("utf-8"))
    if not isinstance(plants, list) or not plants:
        raise ValueError("content/plants.json must contain a non-empty list.")
    ids: list[str] = []
    for plant in plants:
        if not isinstance(plant, dict):
            raise ValueError("Every plant entry must be a JSON object.")
        plant_id = plant.get("id")
        if not isinstance(plant_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", plant_id):
            raise ValueError("Plant IDs must contain only letters, digits, underscores, or hyphens.")
        ids.append(plant_id)
    if len(ids) != len(set(ids)):
        raise ValueError("Plant IDs in content/plants.json are not unique.")
    return raw, plants


def source_for(plant_id: str, generated_dir: Path, cabbage_source: Path) -> Path:
    return cabbage_source if plant_id == "cabbage" else generated_dir / f"{plant_id}.png"


def encode_webp(source: Path, quality: int) -> tuple[bytes, int]:
    if not source.is_file():
        raise FileNotFoundError(source)
    png_size = source.stat().st_size
    try:
        with Image.open(source) as image:
            image.load()
            if image.format != "PNG":
                raise ValueError(f"Expected PNG input, received {image.format}: {source}")
            if image.size != (1024, 1024):
                raise ValueError(f"Expected 1024x1024 image, received {image.size}: {source}")
            if image.mode not in ("RGB", "RGBA"):
                image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
            buffer = io.BytesIO()
            image.save(buffer, format="WEBP", quality=quality, method=6)
    except (OSError, ValueError) as error:
        raise ValueError(f"Invalid source image {source}: {error}") from error
    return buffer.getvalue(), png_size


def prepare_assets(
    plants: list[dict[str, object]],
    generated_dir: Path,
    cabbage_source: Path,
    quality: int,
) -> tuple[list[Asset], list[str]]:
    assets: list[Asset] = []
    missing: list[str] = []
    for plant in plants:
        plant_id = str(plant["id"])
        source = source_for(plant_id, generated_dir, cabbage_source)
        if not source.is_file():
            missing.append(f"{plant_id}: {source}")
            continue
        data, png_size = encode_webp(source, quality)
        assets.append(Asset(plant_id, source, png_size, data))
    return assets, missing


def report(assets: list[Asset], missing: list[str], expected: int) -> None:
    png_total = sum(asset.png_size for asset in assets)
    webp_total = sum(len(asset.webp_data) for asset in assets)
    print(f"Validated images: {len(assets)}/{expected}")
    if missing:
        print("Missing images:")
        for item in missing:
            print(f"  - {item}")
        print("No files were written. Complete generation before applying.")
        return
    saved = png_total - webp_total
    percentage = (saved / png_total * 100) if png_total else 0.0
    print(f"PNG total:  {png_total:,} bytes")
    print(f"WebP total: {webp_total:,} bytes")
    print(f"Estimated savings: {saved:,} bytes ({percentage:.1f}%)")


def write_exclusive(path: Path, data: bytes) -> None:
    """Write a new file without ever replacing a pre-existing file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        # Hard-linking a sibling temp file atomically fails if the final path exists.
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def commit_assets(assets: list[Asset], output_dir: Path) -> None:
    if output_dir.exists():
        raise FileExistsError(f"Refusing to overwrite existing image directory: {output_dir}")
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    stage = output_dir.parent / f".{output_dir.name}.stage-{uuid.uuid4().hex}"
    stage.mkdir()
    try:
        for asset in assets:
            destination = stage / f"{asset.plant_id}.webp"
            with destination.open("xb") as stream:
                stream.write(asset.webp_data)
                stream.flush()
                os.fsync(stream.fileno())
        # On Windows, rename fails if output_dir appeared after the first check.
        if output_dir.exists():
            raise FileExistsError(f"Refusing to overwrite existing image directory: {output_dir}")
        os.rename(stage, output_dir)
    except Exception:
        if stage.exists():
            for child in stage.iterdir():
                child.unlink(missing_ok=True)
            stage.rmdir()
        raise


def save_backup(raw: bytes, backup_dir: Path) -> Path:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = backup_dir / f"plants.json.before-holiday-watercolor-{timestamp}.bak"
    write_exclusive(backup, raw)
    return backup


def atomic_write(path: Path, data: bytes) -> None:
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def apply_import(
    raw_json: bytes,
    plants: list[dict[str, object]],
    assets: list[Asset],
    output_dir: Path = OUTPUT_DIR,
    plants_path: Path = PLANTS_PATH,
    backup_dir: Path = BACKUP_DIR,
) -> Path:
    if output_dir.exists():
        raise FileExistsError(f"Refusing to overwrite existing image directory: {output_dir}")
    data_by_id = {asset.plant_id: asset for asset in assets}
    if len(data_by_id) != len(plants):
        raise ValueError("A complete, unique image set is required before applying.")
    updated = []
    for original in plants:
        plant = dict(original)
        plant["image"] = f"/images/holiday-watercolor/{plant['id']}.webp"
        updated.append(plant)
    updated_json = (json.dumps(updated, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    commit_assets(assets, output_dir)
    backup = save_backup(raw_json, backup_dir)
    try:
        atomic_write(plants_path, updated_json)
    except Exception:
        # Preserve the newly created images and backup for recovery. The existing
        # plants.json remains intact because its update is an atomic replacement.
        raise RuntimeError(f"Image set is staged but JSON update failed. Backup: {backup}") from None
    return backup


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="stage images and update plants.json after validation")
    parser.add_argument("--quality", type=int, default=88, help="WebP quality from 1 to 100 (default: 88)")
    args = parser.parse_args(argv)
    if not 1 <= args.quality <= 100:
        parser.error("--quality must be between 1 and 100")
    try:
        raw_json, plants = load_plants()
        assets, missing = prepare_assets(plants, GENERATED_DIR, CABBAGE_SOURCE, args.quality)
        report(assets, missing, len(plants))
        if missing:
            return 2
        if not args.apply:
            print("Dry run only. Pass --apply after reviewing the complete set.")
            return 0
        backup = apply_import(raw_json, plants, assets)
        print(f"Saved {len(assets)} WebP files to {OUTPUT_DIR}")
        print(f"Updated {PLANTS_PATH}")
        print(f"Saved original JSON backup to {backup}")
        return 0
    except (FileExistsError, FileNotFoundError, OSError, ValueError, json.JSONDecodeError, RuntimeError) as error:
        print(f"Import stopped: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
