# ファイル名パーサーのゲージ長・種別・CSV 列を確認する。

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from build_gauge_db import CSV_FIELDS, parse_args
from filename_parser import build_filename_rows, parse_filename, select_vendors
from normalize import load_profiles, model_norm, vendor_profile


def row_for(profiles, vendor, stem):
    return parse_filename(stem, vendor, vendor_profile(profiles, vendor))


class FilenameParserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profiles = load_profiles(ROOT / "config" / "vendor_profiles.yaml")

    def test_cli_keeps_pdf_flow_and_adds_filename_flags(self):
        args = parse_args(["--from-filenames", "--vendor", "BIG"])
        self.assertTrue(args.from_filenames)
        self.assertEqual(args.step_dir, "")
        self.assertEqual(parse_args([]).output, "")
        self.assertFalse(parse_args([]).from_filenames)
        enabled = select_vendors(self.profiles, "")
        self.assertEqual(
            enabled,
            ["BIG", "NIKKEN", "NTTOOL", "SHOWA TOOL", "YUKIWA", "MariTool", "ISCAR", "Tungaloy", "Kennametal"],
        )
        showa = vendor_profile(self.profiles, "SHOWA TOOL")
        self.assertEqual(showa["filename_parser"]["step_folder"], "聖和精機株式会社")

    def test_big_suffix_and_categories(self):
        arbor = row_for(self.profiles, "BIG", "BBT50-FMB40F_75")
        self.assertEqual(arbor["gauge_length_mm"], 75.0)
        self.assertEqual(arbor["category_id"], "face_mill_arbor")
        self.assertEqual(arbor["shank_family"], "BBT")
        self.assertFalse(arbor["needs_review"])
        self.assertEqual(row_for(self.profiles, "BIG", "BBT40-FMH22_225-47-60")["gauge_length_mm"], 60.0)
        adapter = row_for(self.profiles, "BIG", "M10-FCM20093-30")
        self.assertEqual(adapter["category_id"], "tool_adapter")
        self.assertEqual(adapter["gauge_length_mm"], 30.0)
        self.assertEqual(row_for(self.profiles, "BIG", "BBT30-JTA6-30")["category_id"], "tool_adapter")
        side = row_for(self.profiles, "BIG", "BBT50-SL50.8-121")
        self.assertEqual(side["category_id"], "side_lock")
        self.assertNotEqual(side["category_id"], "face_mill_arbor")

    def test_nikken_strips_suffixes(self):
        arbor = row_for(self.profiles, "NIKKEN", "BT30-FMA25.4-45_B")
        self.assertEqual(arbor["gauge_length_mm"], 45.0)
        self.assertEqual(arbor["category_id"], "face_mill_arbor")
        self.assertEqual(row_for(self.profiles, "NIKKEN", "BT30-CZF20-100-C3_B")["gauge_length_mm"], 100.0)
        self.assertEqual(row_for(self.profiles, "NIKKEN", "BT30-MMC12C-105-AA_B")["gauge_length_mm"], 105.0)
        self.assertEqual(row_for(self.profiles, "NIKKEN", "BT30-MTA1-45_B")["category_id"], "tool_adapter")
        self.assertEqual(row_for(self.profiles, "NIKKEN", "BT30-SL16C-60_B")["category_id"], "side_lock")
        self.assertEqual(row_for(self.profiles, "NIKKEN", "CAT40-C1-105U-IDU_B")["gauge_length_mm"], 105.0)
        self.assertEqual(row_for(self.profiles, "NIKKEN", "BT30-MMC8C-65-AT_B")["gauge_length_mm"], 65.0)
        self.assertEqual(row_for(self.profiles, "NIKKEN", "BT40-SMB31.75-45_B")["category_id"], "face_mill_arbor")

    def test_nttool_strips_coolant_and_h(self):
        arbor = row_for(self.profiles, "NTTOOL", "HSK100A-FMA25.4A-105-H")
        self.assertEqual(arbor["gauge_length_mm"], 105.0)
        self.assertEqual(arbor["category_id"], "face_mill_arbor")
        self.assertEqual(arbor["shank_family"], "HSK")
        self.assertEqual(row_for(self.profiles, "NTTOOL", "UTS10080-HDC22A-120-H(R)")["gauge_length_mm"], 120.0)
        self.assertEqual(row_for(self.profiles, "NTTOOL", "BT30-PHC10SB-140-NC")["gauge_length_mm"], 140.0)
        self.assertEqual(row_for(self.profiles, "NTTOOL", "BT30-GDC07A-105(R)")["gauge_length_mm"], 105.0)
        self.assertEqual(row_for(self.profiles, "NTTOOL", "BT30-JTA2-30")["category_id"], "tool_adapter")
        self.assertEqual(row_for(self.profiles, "NTTOOL", "BT30-SM1-16-30")["category_id"], "face_mill_arbor")
        self.assertEqual(row_for(self.profiles, "NTTOOL", "BT30-SL2-10-60")["category_id"], "side_lock")

    def test_showa_ct_and_sla_is_side_lock(self):
        arbor = row_for(self.profiles, "SHOWA TOOL", "BBT50-FMB60-075")
        self.assertEqual(arbor["gauge_length_mm"], 75.0)
        self.assertEqual(arbor["category_id"], "face_mill_arbor")
        ct = row_for(self.profiles, "SHOWA TOOL", "BBT30-HPC03H-065A-CT")
        self.assertEqual(ct["gauge_length_mm"], 65.0)
        self.assertEqual(ct["model_raw"], "BBT30-HPC03H-065A-CT")
        side = row_for(self.profiles, "SHOWA TOOL", "BBT30-SLA20-075")
        self.assertEqual(side["category_id"], "side_lock")
        self.assertNotEqual(side["category_id"], "face_mill_arbor")
        self.assertEqual(row_for(self.profiles, "SHOWA TOOL", "BT50-FM22-200-50")["category_id"], "face_mill_arbor")
        adapter_rules = [
            rule for rule in vendor_profile(self.profiles, "SHOWA TOOL")["filename_parser"]["category_rules"]
            if rule["category_id"] == "tool_adapter"
        ]
        self.assertEqual(adapter_rules[0]["patterns"], [])

    def test_yukiwa_and_maritool_units(self):
        arbor = row_for(self.profiles, "YUKIWA", "BBT30-FMA22-40")
        self.assertEqual(arbor["gauge_length_mm"], 40.0)
        self.assertEqual(arbor["category_id"], "face_mill_arbor")
        self.assertEqual(row_for(self.profiles, "YUKIWA", "BT40-JTA6-90")["category_id"], "tool_adapter")
        self.assertEqual(row_for(self.profiles, "YUKIWA", "BT40-HSL20-90")["category_id"], "side_lock")
        inch = row_for(self.profiles, "MariTool", "BT30-FMA.500-1.5D__18311")
        self.assertAlmostEqual(inch["gauge_length_mm"], 38.1, places=3)
        self.assertEqual(inch["unit_raw"], "inch")
        self.assertEqual(inch["category_id"], "face_mill_arbor")
        self.assertEqual(inch["model_norm"], model_norm("BT30-FMA.500-1.5D__18311"))
        mm = row_for(self.profiles, "MariTool", "BT15-ER11-40__27062")
        self.assertEqual(mm["gauge_length_mm"], 40.0)
        self.assertEqual(mm["unit_raw"], "mm")
        short = row_for(self.profiles, "MariTool", "BT30-EM.750-.9D__23480")
        self.assertAlmostEqual(short["gauge_length_mm"], 22.86, places=3)
        self.assertEqual(row_for(self.profiles, "MariTool", "BT30-SSA.375-1.75D__25711")["category_id"], "tool_adapter")
        self.assertEqual(row_for(self.profiles, "MariTool", "BT30-EM10-30D__17860")["category_id"], "side_lock")
        wf = row_for(self.profiles, "MariTool", "BT30-ER16-60-WF__16403")
        self.assertEqual(wf["gauge_length_mm"], 60.0)
        self.assertEqual(row_for(self.profiles, "MariTool", "BT30-ER32-60-W__15690")["gauge_length_mm"], 60.0)
        self.assertEqual(row_for(self.profiles, "MariTool", "BT30-SK10-60D-HT__23508")["gauge_length_mm"], 60.0)

    def test_iscar_and_tungaloy_last_x(self):
        multi = row_for(self.profiles, "ISCAR", "3372747-BT40 FC SEM32X78X60C")
        self.assertEqual(multi["gauge_length_mm"], 60.0)
        self.assertEqual(multi["category_id"], "face_mill_arbor")
        self.assertEqual(row_for(self.profiles, "ISCAR", "3325353-BT30 FC EM20X80")["category_id"], "side_lock")
        self.assertEqual(row_for(self.profiles, "ISCAR", "4559736-BT50 FC MB50X120")["category_id"], "tool_adapter")
        spaced = row_for(self.profiles, "ISCAR", "3417320-BT40 FC SRKIN 20X90 CX")
        self.assertEqual(spaced["gauge_length_mm"], 90.0)
        self.assertFalse(spaced["needs_review"])
        self.assertEqual(row_for(self.profiles, "ISCAR", "3431618-C5 AD BT50FC X40")["category_id"], "tool_adapter")
        self.assertEqual(row_for(self.profiles, "ISCAR", "3487897-MM S-A-H045-BT30FC-T08-H")["category_id"], "tool_adapter")
        inch = row_for(self.profiles, "Tungaloy", "4501477 - CAT40SEM1-1-2X2.406 - Basic-mm")
        self.assertAlmostEqual(inch["gauge_length_mm"], 61.112, places=3)
        self.assertEqual(inch["unit_raw"], "inch")
        self.assertEqual(inch["category_id"], "face_mill_arbor")
        mm = row_for(self.profiles, "Tungaloy", "3319748 - HSKA63SRKIN8X120CX - Basic-mm")
        self.assertEqual(mm["gauge_length_mm"], 120.0)
        self.assertEqual(mm["unit_raw"], "mm")
        self.assertEqual(row_for(self.profiles, "Tungaloy", "4500640 - HSKA50EM6X80E - Basic-mm")["category_id"], "side_lock")
        self.assertEqual(row_for(self.profiles, "Tungaloy", "4500394 - BT40MT2X120 - Basic-mm")["category_id"], "tool_adapter")
        self.assertEqual(row_for(self.profiles, "Tungaloy", "4501488 - CAT40 STUB 1X4.000 - Basic-mm")["category_id"], "face_mill_arbor")
        failed = row_for(self.profiles, "ISCAR", "4509909-BT40 FC FM40")
        self.assertEqual(failed["gauge_length_mm"], "")
        self.assertTrue(failed["needs_review"])
        self.assertEqual(failed["review_reason"], "filename_parse_failed")
        self.assertEqual(failed["confidence"], 0.0)
        self.assertEqual(failed["source_pdf"], "filename")

    def test_kennametal_mm_and_inch_digits(self):
        mm = row_for(self.profiles, "Kennametal", "BT40BSMC27055M")
        self.assertEqual(mm["gauge_length_mm"], 55.0)
        self.assertEqual(mm["unit_raw"], "mm")
        self.assertEqual(mm["category_id"], "face_mill_arbor")
        inch = row_for(self.profiles, "Kennametal", "BT30EM012236")
        self.assertAlmostEqual(inch["gauge_length_mm"], 59.944, places=3)
        self.assertEqual(inch["unit_raw"], "inch")
        self.assertEqual(inch["category_id"], "side_lock")
        ten = row_for(self.profiles, "Kennametal", "CV50EM0751000")
        self.assertAlmostEqual(ten["gauge_length_mm"], 254.0, places=3)
        self.assertEqual(row_for(self.profiles, "Kennametal", "BT30EMFC10060M")["category_id"], "side_lock")
        self.assertNotEqual(row_for(self.profiles, "Kennametal", "BT30EMFC10060M")["category_id"], "face_mill_arbor")
        self.assertEqual(row_for(self.profiles, "Kennametal", "BT40BDL10049M")["category_id"], "tool_adapter")
        self.assertEqual(row_for(self.profiles, "Kennametal", "SS10DL10100M")["category_id"], "face_mill_arbor")

    def test_kennametal_cs_is_face_mill_arbor(self):
        cs = row_for(self.profiles, "Kennametal", "BT40CS16055M")
        self.assertEqual(cs["gauge_length_mm"], 55.0)
        self.assertEqual(cs["category_id"], "face_mill_arbor")
        self.assertEqual(row_for(self.profiles, "Kennametal", "DV50CS32055M")["category_id"], "face_mill_arbor")
        self.assertEqual(row_for(self.profiles, "Kennametal", "HSK63ACS16060M")["category_id"], "face_mill_arbor")
        self.assertEqual(row_for(self.profiles, "Kennametal", "KM4X63CS16060M")["category_id"], "face_mill_arbor")
        self.assertEqual(row_for(self.profiles, "Kennametal", "KM40TSCS16036M")["category_id"], "face_mill_arbor")
        hcsl = row_for(self.profiles, "Kennametal", "BT40BHCSL12170M")
        self.assertEqual(hcsl["category_id"], "other")
        self.assertNotEqual(hcsl["category_id"], "face_mill_arbor")

    def test_review_range_and_duplicate_stems(self):
        short = row_for(self.profiles, "BIG", "BT40-FMA22-10")
        self.assertEqual(short["gauge_length_mm"], 10.0)
        self.assertTrue(short["needs_review"])
        self.assertEqual(short["review_reason"], "gauge_out_of_range")
        long = row_for(self.profiles, "BIG", "BT40-FMA22-600")
        self.assertEqual(long["review_reason"], "gauge_out_of_range")
        missing = row_for(self.profiles, "BIG", "BT40-NO-GAUGE")
        self.assertEqual(missing["review_reason"], "filename_parse_failed")
        self.assertEqual(list(row_for(self.profiles, "BIG", "BBT50-FMB40F_75")), CSV_FIELDS)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            first = root / "BIG" / "a"
            second = root / "BIG" / "nested"
            showa = root / "聖和精機株式会社"
            first.mkdir(parents=True)
            second.mkdir(parents=True)
            showa.mkdir()
            (first / "BT40-FMA22-90.stp").write_text("a", encoding="utf-8")
            (second / "BT40-FMA22-90.step").write_text("b", encoding="utf-8")
            (second / "BT40-JTA1-45.stp").write_text("c", encoding="utf-8")
            (showa / "BBT30-SLA20-075.step").write_text("d", encoding="utf-8")
            big_rows = build_filename_rows("BIG", root, vendor_profile(self.profiles, "BIG"))
            self.assertEqual(sorted(row["model_raw"] for row in big_rows), ["BT40-FMA22-90", "BT40-JTA1-45"])
            showa_rows = build_filename_rows("SHOWA TOOL", root, vendor_profile(self.profiles, "SHOWA TOOL"))
            self.assertEqual(showa_rows[0]["model_raw"], "BBT30-SLA20-075")
            self.assertEqual(showa_rows[0]["category_id"], "side_lock")


if __name__ == "__main__":
    unittest.main()
