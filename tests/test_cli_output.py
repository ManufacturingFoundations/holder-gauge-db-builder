# CLI の --output と、入力未指定時の停止を確認する。

from __future__ import annotations

import csv
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from build_gauge_db import CSV_FIELDS, main, parse_args, resolve_output_dir, write_csv


def file_digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sample_row(vendor, model):
    row = {field: "" for field in CSV_FIELDS}
    row.update({
        "vendor": vendor,
        "model_raw": model,
        "model_norm": model.replace("-", ""),
        "gauge_length_mm": "75",
        "needs_review": "",
    })
    return row


class CliOutputTest(unittest.TestCase):
    def test_default_output_is_project_output(self):
        self.assertEqual(parse_args([]).output, "")
        self.assertEqual(resolve_output_dir(""), ROOT / "output")
        self.assertEqual(resolve_output_dir("output"), ROOT / "output")

    def test_blank_input_and_step_dir_stop_safely(self):
        self.assertEqual(main([]), 2)
        self.assertEqual(main(["--from-filenames"]), 2)

    def test_merge_only_uses_specified_output_folder(self):
        default_merged = ROOT / "output" / "all_vendors_gauge_db.csv"
        before = file_digest(default_merged) if default_merged.is_file() else None
        with tempfile.TemporaryDirectory() as folder:
            output_dir = Path(folder) / "csv_out"
            write_csv(output_dir / "BIG_gauge_db.csv", [sample_row("BIG", "BBT50-FMB40F-75")])
            write_csv(output_dir / "NIKKEN_gauge_db.csv", [sample_row("NIKKEN", "BT40-C20-105")])
            write_csv(output_dir / "spot_BIG_demo_gauge_db.csv", [sample_row("BIG", "SPOT")])
            code = main(["--merge-only", "--output", str(output_dir)])
            self.assertEqual(code, 0)
            merged = output_dir / "all_vendors_gauge_db.csv"
            self.assertTrue(merged.is_file())
            with merged.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            models = sorted(row["model_raw"] for row in rows)
            self.assertEqual(models, ["BBT50-FMB40F-75", "BT40-C20-105"])
        if before is not None:
            self.assertEqual(file_digest(default_merged), before)

    def test_catalog_csvs_go_to_specified_output(self):
        default_merged = ROOT / "output" / "all_vendors_gauge_db.csv"
        before = file_digest(default_merged) if default_merged.is_file() else None
        with tempfile.TemporaryDirectory() as folder:
            catalog = Path(folder) / "catalog" / "BIG"
            catalog.mkdir(parents=True)
            output_dir = Path(folder) / "csv_out"
            code = main([
                "--input", str(catalog.parent),
                "--vendor", "BIG",
                "--output", str(output_dir),
            ])
            self.assertEqual(code, 0)
            self.assertTrue((output_dir / "BIG_gauge_db.csv").is_file())
            self.assertTrue((output_dir / "BIG_needs_review.csv").is_file())
            self.assertTrue((output_dir / "all_vendors_gauge_db.csv").is_file())
            spot_code = main([
                "--input", str(catalog.parent),
                "--vendor", "BIG",
                "--pdf", "demo",
                "--pages", "1",
                "--output", str(output_dir),
            ])
            self.assertEqual(spot_code, 0)
            self.assertTrue((output_dir / "spot_BIG_demo_gauge_db.csv").is_file())
        if before is not None:
            self.assertEqual(file_digest(default_merged), before)

    def test_from_filenames_writes_to_specified_output(self):
        default_csv = ROOT / "output" / "BIG_gauge_db.csv"
        before = file_digest(default_csv) if default_csv.is_file() else None
        with tempfile.TemporaryDirectory() as folder:
            step_root = Path(folder) / "step"
            vendor_dir = step_root / "BIG"
            vendor_dir.mkdir(parents=True)
            (vendor_dir / "BBT50-FMB40F_75.step").write_text("ISO-10303-21;", encoding="utf-8")
            output_dir = Path(folder) / "csv_out"
            code = main([
                "--from-filenames",
                "--vendor", "BIG",
                "--step-dir", str(step_root),
                "--output", str(output_dir),
            ])
            self.assertEqual(code, 0)
            written = output_dir / "BIG_gauge_db.csv"
            self.assertTrue(written.is_file())
            with written.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["vendor"], "BIG")
            self.assertFalse((ROOT / "output" / "csv_out").exists())
        if before is not None:
            self.assertEqual(file_digest(default_csv), before)


if __name__ == "__main__":
    unittest.main()
