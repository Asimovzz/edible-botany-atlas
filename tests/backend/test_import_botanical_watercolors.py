"""Safety checks for importing a complete, reviewed botanical image set."""

import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "import_botanical_watercolors.py"
SPEC = importlib.util.spec_from_file_location("import_botanical_watercolors_test_target", SCRIPT)
importer = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = importer
SPEC.loader.exec_module(importer)


def write_png(path: Path, color: tuple[int, int, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (1024, 1024), color).save(path, format="PNG")


class ImportBotanicalWatercolorsTest(unittest.TestCase):
    def test_dry_run_plan_uses_reviewed_cabbage_and_reports_missing_plant(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            generated = root / "generated"
            cabbage = root / "cabbage.png"
            write_png(cabbage, (40, 150, 60))
            write_png(generated / "napa.png", (80, 180, 90))
            plants = [{"id": "cabbage"}, {"id": "napa"}, {"id": "carrot"}]

            assets, missing = importer.prepare_assets(plants, generated, cabbage, 88)

            self.assertEqual([asset.plant_id for asset in assets], ["cabbage", "napa"])
            self.assertTrue(any(item.startswith("carrot:") for item in missing))
            self.assertTrue(all(asset.webp_data.startswith(b"RIFF") for asset in assets))

    def test_apply_updates_json_and_keeps_original_backup(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            generated = root / "generated"
            cabbage_source = root / "cabbage.png"
            write_png(cabbage_source, (40, 150, 60))
            write_png(generated / "napa.png", (80, 180, 90))
            plants = [{"id": "cabbage", "name": "结球甘蓝", "image": "/old-cabbage.webp"},
                      {"id": "napa", "name": "大白菜", "image": "/old-napa.webp"}]
            original = (json.dumps(plants, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
            plants_path = root / "content" / "plants.json"
            plants_path.parent.mkdir(parents=True)
            plants_path.write_bytes(original)
            assets, missing = importer.prepare_assets(plants, generated, cabbage_source, 88)
            self.assertFalse(missing)

            output_dir = root / "images" / "holiday-watercolor"
            backup_dir = root / "deliverables"
            backup = importer.apply_import(original, plants, assets, output_dir, plants_path, backup_dir)

            updated = json.loads(plants_path.read_text(encoding="utf-8"))
            self.assertEqual(updated[0]["image"], "/images/holiday-watercolor/cabbage.webp")
            self.assertEqual(updated[1]["image"], "/images/holiday-watercolor/napa.webp")
            self.assertEqual(backup.read_bytes(), original)
            self.assertEqual(len(list(output_dir.glob("*.webp"))), 2)

    def test_existing_output_directory_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            output_dir = root / "holiday-watercolor"
            output_dir.mkdir()
            existing = output_dir / "keep.webp"
            existing.write_bytes(b"existing content")
            asset = importer.Asset("napa", root / "napa.png", 1, b"RIFFfake")

            with self.assertRaises(FileExistsError):
                importer.commit_assets([asset], output_dir)

            self.assertEqual(existing.read_bytes(), b"existing content")
            self.assertEqual(list(output_dir.iterdir()), [existing])


if __name__ == "__main__":
    unittest.main()
