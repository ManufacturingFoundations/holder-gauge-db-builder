# 正規化、検算、ページ判定、CSV 文字コードを確認する。

from __future__ import annotations

import csv
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from build_gauge_db import CSV_FIELDS, merge_vendor_csvs, write_csv
from catalog_extract import catalog_rows, is_accessory_model
from normalize import (
    complete_order_code,
    expand_order_matrix,
    is_excluded_model,
    l1_from_tables,
    map_category,
    model_norm,
    normalize_row,
    parse_shank,
    restore_model,
    to_mm,
    vendor_profile,
    load_profiles,
)
from pdf_extract import SHANK_RE, classify_page, looks_legend_page, looks_toc_page, squeeze_spaced_alnum, strip_footnote_markers
from validate import looks_concatenated_model, validate_rows


class PipelineTest(unittest.TestCase):
    def test_model_norm_and_shank(self):
        self.assertEqual(model_norm("BT40-C20-105"), "BT40C20105")
        self.assertEqual(parse_shank("BT40-C20-105"), ("BT", "40"))
        self.assertEqual(parse_shank("HSK-A63"), ("HSK", "63"))
        self.assertEqual(parse_shank("A63.190.DL10"), ("HSK", "63"))
        self.assertEqual(parse_shank("A10.180.DL10.100"), ("HSK", "100"))
        restored = normalize_row(
            {"model_raw": "NDC7", "gauge_length": 68, "unit_raw": "mm", "category_raw": "BT30 ニュードリルミルチャック"},
            "YUKIWA",
            {},
            "a.pdf",
            1,
        )
        self.assertEqual(restored["model_raw"], "BT30-NDC7")
        self.assertEqual(restored["shank_family"], "BT")
        self.assertEqual(parse_shank("C6"), ("CAPTO", "6"))
        self.assertEqual(parse_shank("SK40"), ("SK", "40"))
        self.assertEqual(parse_shank("40.490.DL10"), ("SK", "40"))
        self.assertEqual(parse_shank("40.305"), ("SK", "40"))
        self.assertEqual(parse_shank("CC6.190.DL10"), ("CAPTO", "6"))
        self.assertEqual(parse_shank("DV50"), ("SK", "50"))
        self.assertEqual(parse_shank("PSC63"), ("PSC", "63"))
        self.assertEqual(parse_shank("JIS · BT 3 0"), ("BT", "30"))
        self.assertEqual(parse_shank("BT3O"), ("BT", "30"))
        self.assertEqual(parse_shank("BT-P30"), ("BT", "30"))
        self.assertEqual(parse_shank("A32.140.03"), ("HSK", "32"))
        self.assertEqual(parse_shank("HSK-E25"), ("HSK", "E25"))
        self.assertEqual(parse_shank("E25.185.03"), ("HSK", "E25"))
        self.assertEqual(parse_shank("HSK-F63"), ("HSK", "F63"))
        self.assertEqual(parse_shank("F63.140.03"), ("HSK", "F63"))
        self.assertEqual(parse_shank("PSC 40 40.490.DL10"), ("PSC", "40"))
        psc_row = normalize_row(
            {"model_raw": "CC4.190.DL10", "gauge_length": 45.5, "unit_raw": "mm", "shank_raw": "40", "category_raw": "DUO-LOCK"},
            "HAIMER",
            {},
            "catalog-psc-tool-holders-jp-en.pdf",
            8,
            page_text="ISO 26623-1 · PSC 40",
        )
        self.assertEqual((psc_row["shank_family"], psc_row["shank_size"]), ("PSC", "40"))
        table = [[None, "10", "12,2", "28", "50 1)", "6830.300605"]]
        self.assertEqual(l1_from_tables("BT30-6830.300605", [table], "L3 L1"), 50.0)
        self.assertEqual(parse_shank("SK10"), ("", ""))
        self.assertTrue(SHANK_RE.search("SK40 DIN 69871"))
        self.assertTrue(SHANK_RE.search("MAS-BT"))

    def test_inch_to_mm(self):
        self.assertEqual(to_mm(2, "inch"), 50.8)

    def test_category_profile(self):
        profiles = load_profiles(ROOT / "config" / "vendor_profiles.yaml")
        schunk = vendor_profile(profiles, "SCHUNK")
        big = vendor_profile(profiles, "BIG")
        self.assertEqual(map_category("TENDO Silver", "HSK-A63", schunk), "hydro_chuck")
        self.assertEqual(map_category("MEGA NEW BABY CHUCK", "BBT30", big), "collet_chuck")
        emuge = vendor_profile(profiles, "EMUGE-FRANKEN")
        overridden = normalize_row(
            {
                "model_raw": "FPC20",
                "gauge_length": 80,
                "unit_raw": "mm",
                "category_raw": "FPC",
                "category_id": "tap_holder",
            },
            "EMUGE-FRANKEN",
            emuge,
            "a.pdf",
            1,
        )
        self.assertEqual(overridden["category_id"], "milling_chuck")
        haimer = vendor_profile(profiles, "HAIMER")
        power_collet = normalize_row(
            {
                "model_raw": "40.450.20",
                "gauge_length": 80,
                "unit_raw": "mm",
                "category_raw": "POWER COLLET",
                "category_id": "shrink_fit",
            },
            "HAIMER",
            haimer,
            "a.pdf",
            1,
        )
        self.assertEqual(power_collet["category_id"], "collet_chuck")
        nikken = vendor_profile(profiles, "NIKKEN")
        self.assertTrue(is_excluded_model("DL10", haimer))
        self.assertTrue(is_excluded_model("SK10", nikken))
        self.assertFalse(is_excluded_model("SK40-FPC20", emuge))

    def test_candidate_filter(self):
        text = "BT40 ミーリングチャック\n型番 L\nBT40-C20-105 105\nBT40-C20-120 120\nBT40-C32-105 105\n"
        candidate, needs_vlm, _reason = classify_page(text, [[["BT40-C20-105", "105"], ["BT40-C20-120", "120"], ["BT40-C32-105", "105"]]])
        self.assertTrue(candidate)
        self.assertFalse(needs_vlm)
        candidate, needs_vlm, _reason = classify_page("目次\n安全上の注意\nこのページは製品の使い方だけを説明します。寸法表はありません。", [])
        self.assertFalse(candidate)
        candidate, needs_vlm, _reason = classify_page("目次 Contents\nBT30-SGC スーパーG1チャック\nBT40-SGC\nBT50-SGC\n" + ("・" * 20), [])
        self.assertFalse(candidate)
        self.assertFalse(needs_vlm)
        candidate, needs_vlm, _reason = classify_page("", [], scanned=True)
        self.assertTrue(candidate)
        self.assertTrue(needs_vlm)
        candidate, needs_vlm, _reason = classify_page("", [], scanned=False)
        self.assertFalse(candidate)
        self.assertEqual(SHANK_RE.findall("大阪府大東市南新田 TEL 072-869-5810"), [])
        self.assertTrue(SHANK_RE.search("BT40-C20-105"))
        self.assertEqual(restore_model("C20-105", "BT40-"), "BT40-C20-105")
        self.assertEqual(restore_model("K-RAC", "K-"), "K-RAC")
        self.assertEqual(restore_model("A40.147.03.1", "A40.140"), "A40.147.03.1")
        self.assertEqual(restore_model("F3101I53.1", "F3101I51"), "F3101I53.1")
        self.assertEqual(restore_model(".03.1", "A40.147"), "A40.147.03.1")
        self.assertEqual(restore_model(".501410", "6476"), "6476.501410")
        self.assertEqual(restore_model("40.305", "40.300"), "40.305")
        self.assertTrue(looks_concatenated_model("40.30040.305"))
        spaced = "D I N  I S O  738 8 - 1  · S K 4 0\n型番 L\n40.490.DL10 80\n40.490.DL12 90\n40.490.DL16 100\n"
        self.assertIn("SK40", squeeze_spaced_alnum(spaced))
        candidate, _needs_vlm, _reason = classify_page(spaced, [])
        self.assertTrue(candidate)
        self.assertEqual(strip_footnote_markers("80 1)\n1) バックアップスクリュー"), "80\n1) バックアップスクリュー")
        self.assertEqual(strip_footnote_markers("801)\n1) バックアップスクリュー"), "80\n1) バックアップスクリュー")
        self.assertEqual(strip_footnote_markers("501"), "501")
        self.assertEqual(strip_footnote_markers("DIN 69871)\n1) バックアップスクリュー"), "DIN 69871)\n1) バックアップスクリュー")

    def test_validate_flags(self):
        rows = [
            normalize_row(
                {"model_raw": "BT40-C20-105", "gauge_length": 90, "unit_raw": "mm", "category_raw": "ミーリングチャック"},
                "NIKKEN",
                {},
                "a.pdf",
                1,
            ),
            normalize_row(
                {"model_raw": "BT40-C20-105", "gauge_length": 105, "unit_raw": "mm", "category_raw": "ミーリングチャック"},
                "NIKKEN",
                {},
                "a.pdf",
                2,
            ),
            normalize_row(
                {"model_raw": "HSK63A-TEST", "gauge_length": 8, "unit_raw": "mm"},
                "NIKKEN",
                {},
                "a.pdf",
                3,
            ),
        ]
        validate_rows(rows)
        self.assertTrue(rows[0]["needs_review"])
        self.assertIn("型番の長さ数字と不一致", rows[0]["review_reason"])
        self.assertTrue(rows[1]["needs_review"])
        self.assertIn("同一型番でゲージ長が矛盾", rows[1]["review_reason"])
        self.assertIn("ゲージ長が範囲外", rows[2]["review_reason"])
        messy = [
            normalize_row(
                {"model_raw": "BT40-C20C-70,90,105", "gauge_length": 80, "unit_raw": "mm", "shank_raw": "BT40"},
                "NIKKEN",
                {},
                "a.pdf",
                1,
            )
        ]
        validate_rows(messy)
        self.assertIn("型番が1件に分かれていない", messy[0]["review_reason"])
        abbreviated = [
            normalize_row(
                {"model_raw": "A63.1H20... 6", "gauge_length": 85.063, "unit_raw": "mm", "shank_raw": "HSK-A63"},
                "HAIMER",
                {},
                "a.pdf",
                1,
            )
        ]
        validate_rows(abbreviated)
        self.assertTrue(abbreviated[0]["needs_review"])
        self.assertIn("型番が省略表記のまま", abbreviated[0]["review_reason"])
        self.assertIn("mm単位で不自然な小数桁", abbreviated[0]["review_reason"])
        concat = [
            normalize_row(
                {"model_raw": "A40.140A40.147.03.1", "gauge_length": 120, "unit_raw": "mm", "shank_raw": "HSK-A40", "gauge_symbol_raw": "A"},
                "HAIMER",
                {},
                "a.pdf",
                1,
            )
        ]
        self.assertTrue(looks_concatenated_model("A40.140A40.147.03.1"))
        self.assertTrue(looks_concatenated_model("F3101I51F3101I53.1"))
        validate_rows(concat, page_texts={("a.pdf", 1): "A40.147.03.1 120"})
        self.assertIn("型番連結の疑い", concat[0]["review_reason"])
        missing = [
            normalize_row(
                {"model_raw": "40.999.ZZ99", "gauge_length": 77, "unit_raw": "mm", "shank_raw": "SK40", "gauge_symbol_raw": ".30"},
                "HAIMER",
                {},
                "Master-catalog_JP.pdf",
                234,
            )
        ]
        validate_rows(missing, page_texts={("Master-catalog_JP.pdf", 234): "40.490.DL10 80"})
        self.assertIn("PDF原文にゲージ長が見当たらない", missing[0]["review_reason"])
        self.assertIn("PDF原文に型番が見当たらない", missing[0]["review_reason"])
        self.assertIn("ゲージ記号が不自然", missing[0]["review_reason"])
        incomplete = [
            normalize_row(
                {"model_raw": "40.305", "gauge_length": 50, "unit_raw": "mm", "shank_raw": "SK40", "gauge_symbol_raw": "A"},
                "HAIMER",
                {},
                "a.pdf",
                1,
            )
        ]
        validate_rows(incomplete, page_texts={("a.pdf", 1): "40.305 50"})
        self.assertIn("型番サフィックスが欠けている", incomplete[0]["review_reason"])

    def test_inch_gauge_matches_pdf_text(self):
        row = normalize_row(
            {
                "model_raw": "BT40-C20-105",
                "gauge_length": 1.38,
                "unit_raw": "inch",
                "shank_raw": "BT40",
                "gauge_symbol_raw": "A",
                "category_raw": "milling chuck",
            },
            "HAIMER",
            {},
            "Tool-holders_US.pdf",
            12,
        )
        self.assertEqual(row["gauge_length_mm"], 35.052)
        validate_rows([row], page_texts={("Tool-holders_US.pdf", 12): "Length A [inch]\nBT40-C20-105  1.38"})
        self.assertNotIn("PDF原文にゲージ長が見当たらない", row.get("review_reason") or "")
        missing = normalize_row(
            {
                "model_raw": "BT40-C20-105",
                "gauge_length": 1.38,
                "unit_raw": "inch",
                "shank_raw": "BT40",
                "gauge_symbol_raw": "A",
            },
            "HAIMER",
            {},
            "Tool-holders_US.pdf",
            13,
        )
        validate_rows([missing], page_texts={("Tool-holders_US.pdf", 13): "BT40-C20-105  2.76"})
        self.assertIn("PDF原文にゲージ長が見当たらない", missing["review_reason"])

    def test_out_of_range_row_does_not_poison_same_model(self):
        good = normalize_row(
            {
                "model_raw": "BT40-C20-105",
                "gauge_length": 70.104,
                "unit_raw": "mm",
                "shank_raw": "BT40",
                "gauge_symbol_raw": "A",
                "category_raw": "milling chuck",
            },
            "HAIMER",
            {},
            "Master-catalog_JP.pdf",
            20,
        )
        bad = normalize_row(
            {
                "model_raw": "BT40-C20-105",
                "gauge_length": 2.76,
                "unit_raw": "mm",
                "shank_raw": "BT40",
                "gauge_symbol_raw": "A",
                "category_raw": "milling chuck",
            },
            "HAIMER",
            {},
            "Tool-holders_US.pdf",
            21,
        )
        validate_rows([good, bad])
        self.assertIn("ゲージ長が範囲外", bad["review_reason"])
        self.assertNotIn("同一型番でゲージ長が矛盾", good.get("review_reason") or "")
        self.assertNotIn("同一型番でゲージ長が矛盾", bad.get("review_reason") or "")
        other = normalize_row(
            {
                "model_raw": "BT40-C20-105",
                "gauge_length": 90.0,
                "unit_raw": "mm",
                "shank_raw": "BT40",
                "gauge_symbol_raw": "A",
            },
            "HAIMER",
            {},
            "Master-catalog_JP.pdf",
            22,
        )
        validate_rows([good, other])
        self.assertIn("同一型番でゲージ長が矛盾", good["review_reason"])
        self.assertIn("同一型番でゲージ長が矛盾", other["review_reason"])

    def test_matrix_and_order_suffix(self):
        text = (
            "締め付け/Clamping Ø D1 [mm]\n"
            "06\n08\n10\n12\n14\n16\n18\n20\n25\n32\n"
            "長さ/Length A [mm]\n"
            "特別短いタイプ/ultrashort\n"
            "—\n—\n—\n—\n—\n35\n35\n40\n60\n70\n"
            "注文番号Order No.\n"
            "40.305…\n"
            ".16\n.18\n.20\n.25\n.32\n"
            "長さ/Length A [mm]\n"
            "短いタイプ/short\n"
            "50\n50\n50\n50\n50\n63\n63\n63\n100\n100\n"
            "注文番号Order No.\n"
            "40.300…\n"
            ".06\n.08\n.10\n.12\n.14\n.16\n.18\n.20\n.25\n.32\n"
        )
        rows = expand_order_matrix(text)
        models = [row["model_raw"] for row in rows]
        self.assertEqual(models[:5], ["40.305.16", "40.305.18", "40.305.20", "40.305.25", "40.305.32"])
        self.assertNotIn("40.305.06", models)
        self.assertIn("40.300.06", models)
        self.assertEqual(rows[0]["gauge_length"], 35.0)
        self.assertEqual(
            complete_order_code("F3131C04.1", "HSK-A63\nF3131C04.1.30\nF3131C06.1.30"),
            "F3131C04.1.30",
        )
        self.assertEqual(
            complete_order_code("A63-F3101C04.1", "F3101C04.1.30"),
            "A63-F3101C04.1.30",
        )
        restored = normalize_row(
            {"model_raw": "F3131C04.1", "gauge_length": 68, "unit_raw": "mm", "shank_raw": "HSK-A63"},
            "EMUGE-FRANKEN",
            {},
            "tap.pdf",
            65,
            page_text="F3131C04.1.30 68",
        )
        self.assertEqual(restored["model_raw"], "A63-F3131C04.1.30")

    def test_csv_bom(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "out.csv"
            write_csv(path, [{field: "" for field in CSV_FIELDS}])
            raw = path.read_bytes()
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
            with path.open(encoding="utf-8-sig", newline="") as handle:
                self.assertEqual(csv.DictReader(handle).fieldnames, CSV_FIELDS)

    def test_merge_skips_spot_csv(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            write_csv(root / "HAIMER_gauge_db.csv", [{"vendor": "HAIMER", "model_raw": "A63.140.03"}])
            write_csv(root / "spot_HAIMER_Master_gauge_db.csv", [{"vendor": "HAIMER", "model_raw": "SPOT"}])
            rows = merge_vendor_csvs(root)
            self.assertEqual([row["model_raw"] for row in rows], ["A63.140.03"])

    def test_psc_row_keeps_own_size(self):
        row = normalize_row(
            {"model_raw": "F3151T04.1", "gauge_length": 89.5, "unit_raw": "mm", "shank_raw": "PSC 40"},
            "EMUGE-FRANKEN",
            {},
            "tap.pdf",
            13,
            page_text="PSC\nPSC 63\nF3150T06.1\nPSC 40\nF3151T04.1",
        )
        self.assertEqual((row["shank_family"], row["shank_size"]), ("PSC", "40"))
        master = normalize_row(
            {"model_raw": "CC6.140.03", "gauge_length": 80, "unit_raw": "mm", "shank_raw": "CAPTO 6"},
            "HAIMER",
            {},
            "Master-catalog_JP.pdf",
            427,
            page_text="ISO 26623-1 · PSC 63\nCC6.140.03",
        )
        self.assertEqual((master["shank_family"], master["shank_size"]), ("PSC", "63"))

    def test_catalog_rows_fix_known_pages(self):
        drill = (
            "ø D1\nø D\nL3\nL1\nシャンクサイズ\n"
            "6\n25\n54\n80\nHSK-A63\nTCWNHS63.060800\n"
        )
        drill_rows = catalog_rows(drill, "EMUGE-FRANKEN")
        self.assertEqual(drill_rows[0]["gauge_length"], 80.0)
        tap = (
            "L 1\nL 2\nSK\nø D\nø D 1\nL 1\nL 2\nG\n"
            "SK 40\n36\n19\n60\n68,4\nM16\n8\n5\n2,1\nF3301I51\n"
        )
        tap_rows = catalog_rows(tap, "EMUGE-FRANKEN")
        self.assertEqual(tap_rows[0]["gauge_length"], 60.0)
        fpc = "BT30\n6493\n30\n53\n60\n82\n.301408\nBT40\n6493\n30\n50\n43\n70\n.401407\n"
        fpc_rows = catalog_rows(fpc, "EMUGE-FRANKEN")
        self.assertEqual(fpc_rows[0]["model_raw"], "6493.301408")
        self.assertEqual(fpc_rows[0]["shank_raw"], "BT30")
        self.assertEqual(fpc_rows[1]["shank_raw"], "BT40")
        haimer = (
            "長さ/Length A [mm]\n55\n55\n注文番号/Order No. 50.550…\n.22.KKB\n.27.KKB\n"
            "注文番号/Order No. 85.300…\n.22\n"
        )
        haimer_rows = catalog_rows(haimer, "HAIMER")
        self.assertEqual([row["model_raw"] for row in haimer_rows], ["50.550.22.KKB", "50.550.27.KKB"])
        self.assertEqual(haimer_rows[0]["gauge_length"], 55.0)
        self.assertTrue(is_accessory_model("A63-83.914.16"))
        overview, _vlm, reason = classify_page(
            "Übersicht Spannsystem PGR · Summary Clamping System PGR\nHSK-A32 - HSK-A100\nBestell-Code 6820\n",
            [],
        )
        self.assertFalse(overview)
        self.assertEqual(reason, "一覧ページ")
        bt_page, _vlm, _reason = classify_page(
            "高精度パワーチャック\nBT-P30\n製品型番 Order code\n6498\n"
            "ø D1 40\nø D3 53\nø D 59\nL 3 59\nL 1 81\n.302008\n"
            "ø D1 40\nø D3 53\nø D 93\nL 3 93\nL 1 120\n.302012\n",
            [],
        )
        self.assertTrue(bt_page)

    def test_non_holder_pages_and_compensation(self):
        mill, _vlm, reason = classify_page(
            "商品番号 Article-Code\nF40 02N N –  H AI M E R MI L L  Al u  S e ries\n"
            "F4002NN*0200C..\n58\n64\n73\n84\n93\n105\n刃長 12\n全長 58\nSK40\n",
            [],
        )
        self.assertFalse(mill)
        self.assertEqual(reason, "ホルダー本体ではない")
        balance, _vlm, reason = classify_page(
            "バランシング技術\nBalancing Technology\nSK40\n80.201.340.01\n0 mm\n",
            [],
        )
        self.assertFalse(balance)
        screws, _vlm, reason = classify_page(
            "アクセサリ\nAccessories\nサイドロックホルダー用 クランピングスクリュー\n"
            "CLAMPING SCREWS FOR WELDON\n40.420.01\n10\n",
            [],
        )
        self.assertFalse(screws)
        holder, _vlm, _reason = classify_page(
            "ツールホルダー\nTool Holders\nSK40\n型番 L\n40.420.01 65\n40.420.02 70\n"
            "40.420.03 75\n別売り クランピングスクリュー\n",
            [],
        )
        self.assertTrue(holder)
        tap = (
            "L 1\nER-GB\nL 2\n"
            "HSK-C32\n34\n16\n81,2\n79,5\n16\n0,9\n0,5\n0,5\nF3150K01.1\n"
        )
        rows = catalog_rows(tap, "EMUGE-FRANKEN")
        self.assertEqual(rows[0]["gauge_length"], 81.2)
        ksn = (
            "L 1\nL 2\nT\nC\nZA\n"
            "HSK-C32\n36\n19\n65\n16\n8\n5\n2,1\nF3301K01.30\n"
            "HSK-C40\n53\n31\n99\n20\n15\n8,5\n2,8\nF3303K02.30\n"
        )
        rows = catalog_rows(ksn, "EMUGE-FRANKEN")
        self.assertEqual(rows[0]["gauge_length"], 65.0)
        self.assertEqual(rows[1]["gauge_length"], 99.0)
        mql = (
            "L 1\nL 2\nL 4\nT\nC\n"
            "HSK-A40\n34\n34\n89,5\n20\n5\n0,5\n0,5\nF3551C02.53.I01\n"
        )
        rows = catalog_rows(mql, "EMUGE-FRANKEN")
        self.assertEqual(rows[0]["gauge_length"], 89.5)
        slim = (
            "L 1\nL 2\nL 4\nT\nC\n"
            "HSK-A63\n25\n22\n125\n32\n5\n0,5\n0,5\nF3671C04.XS.53.A03\n"
        )
        rows = catalog_rows(slim, "EMUGE-FRANKEN")
        self.assertEqual(rows[0]["gauge_length"], 125.0)
        threaded = (
            "L 1\nL 2\nL 4\n"
            "HSK-A63\n34\n68\n32\n5\nM18 x 1\nF3131C04.1.30\n"
        )
        rows = catalog_rows(threaded, "EMUGE-FRANKEN")
        self.assertEqual(rows[0]["gauge_length"], 68.0)
        xtension = (
            "L 1\nL 2\nL 3\nL 4\nT\nC\n"
            "HSK-A63\n35\n22\n25\n210\n32\n124,3\n5\n0,5\n0,5\nF3811C04.53.I01\n"
            "トルクレンチ\n759\nF0900006\n"
        )
        rows = catalog_rows(xtension, "EMUGE-FRANKEN")
        self.assertEqual([row["model_raw"] for row in rows], ["F3811C04.53.I01"])
        self.assertEqual(rows[0]["gauge_length"], 210.0)
        pgr_tap = (
            "L 1\nL 2\nL 3\n"
            "HSK-A50\n34\n24\n108\n25\n57\nM16 x 1\n0,5\n0,5\nF3221C03.1\n"
        )
        rows = catalog_rows(pgr_tap, "EMUGE-FRANKEN")
        self.assertEqual(rows[0]["gauge_length"], 108.0)
        er32 = (
            "L 1\nL 2\nL 4\nT\nC\n"
            "HSK-A63\n45\n50\n108,8\n32\n5\n0,5\n0,5\nF3553C04.53.I01\n"
        )
        rows = catalog_rows(er32, "EMUGE-FRANKEN")
        self.assertEqual(rows[0]["gauge_length"], 108.8)
        self.assertTrue(is_accessory_model("F0900006"))
        fmc = (
            "L\nø D 1\nø D 3\nL 3\nL 1\nø D 2\nh6\nSW\nWAF\n"
            "100\n1 - 6\n13\n28,6\n45\n14\n13\n.14100\n"
        )
        # ベース番号が無い行は型番にならないので、ベースを足す。
        fmc = "6395\n" + fmc
        rows = catalog_rows(fmc, "EMUGE-FRANKEN")
        self.assertEqual(rows[0]["model_raw"], "6395.14100")
        self.assertEqual(rows[0]["gauge_length"], 45.0)
        self.assertTrue(is_accessory_model("6665.014"))
        self.assertTrue(is_accessory_model("6649.0601"))
        coolant, _vlm, reason = classify_page(
            "Zubehör\nAccessories\nクーラントチューブ · Coolant Tubes\nHSK-A40\n29,5\nF330049.02\n"
            "HSK-A50\n33\nF330049.03\nHSK-A63\n36,5\nF330049.04\n",
            [],
        )
        self.assertFalse(coolant)
        self.assertEqual(reason, "ホルダー本体ではない")

    def test_skip_toc_legend_and_keep_product_pages(self):
        toc = (
            "目次 CONTENTS\n"
            "ツーリングシステム 103\n"
            "コレットチャック 104\n"
            "焼きばめホルダ 105\n"
            "フェイスミルアーバ 106\n"
            "サイドロック 107\n"
            "タップホルダ 108\n"
            "アクセサリ 109\n"
        )
        self.assertTrue(looks_toc_page(toc))
        candidate, _vlm, reason = classify_page(toc, [])
        self.assertFalse(candidate)
        self.assertEqual(reason, "目次・索引ページ")
        legend = (
            "型番の呼び方 How to Order\n"
            "HSK63A ER 16 080 M\n"
            "シャンク 把握径 ゲージ長 仕様\n"
            "記号の説明と命名規則\n"
        )
        self.assertTrue(looks_legend_page(legend))
        candidate, _vlm, reason = classify_page(legend, [])
        self.assertFalse(candidate)
        self.assertEqual(reason, "型番凡例ページ")
        product = (
            "BT40 ミーリングチャック\n型番 L\n"
            "BT40-C20-105 105\nBT40-C20-120 120\nBT40-C32-105 105\n"
            "BT40-C32-120 120\n"
        )
        self.assertFalse(looks_toc_page(product))
        self.assertFalse(looks_legend_page(product))
        candidate, _vlm, _reason = classify_page(
            product,
            [[["BT40-C20-105", "105"], ["BT40-C20-120", "120"], ["BT40-C32-105", "105"]]],
        )
        self.assertTrue(candidate)
        profiles = load_profiles(ROOT / "config" / "vendor_profiles.yaml")
        yukiwa = vendor_profile(profiles, "YUKIWA")
        notes = "\n".join(yukiwa.get("prompt_notes") or [])
        self.assertIn("BT30-HGC6-45", notes)
        self.assertIn("二重に付けない", notes)
        prompt = (ROOT / "src" / "llm_extractor.py").read_text(encoding="utf-8")
        self.assertIn("ページ番号をゲージ長として読まない", prompt)
        self.assertIn("凡例ページでは rows を空配列", prompt)
        self.assertIn("刃物単体は抽出しない", prompt)


if __name__ == "__main__":
    unittest.main()
