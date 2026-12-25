# カタログ PDF からメーカー横断のゲージライン CSV を作る。

from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from catalog_extract import catalog_rows, is_accessory_model, is_dimension_model
from filename_parser import build_filename_rows, select_vendors, summarize_rows, vendor_step_dir
from llm_extractor import cache_path, extract_page, load_cache, save_cache
from normalize import (
    complete_order_code,
    expand_order_matrix,
    is_excluded_model,
    l1_from_tables,
    load_profiles,
    normalize_row,
    vendor_profile,
)
from pdf_extract import iter_pdf_pages, list_pdfs, list_vendors, summarize_pdf
from validate import validate_rows

CSV_FIELDS = [
    "vendor",
    "model_raw",
    "model_norm",
    "shank_family",
    "shank_size",
    "category_id",
    "category_raw",
    "gauge_length_mm",
    "gauge_symbol_raw",
    "unit_raw",
    "confidence",
    "needs_review",
    "review_reason",
    "source_pdf",
    "source_page",
]
DEFAULT_INPUT = ""
DEFAULT_STEP_DIR = ""
DEFAULT_OUTPUT = "output"


def write_csv(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({
                field: str(row.get(field, "")).replace("\r", " ").replace("\n", " ")
                for field in CSV_FIELDS
            })


def read_csv(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def safe_name(vendor):
    return vendor.replace(" ", "_")


def is_full_vendor_csv(path):
    name = Path(path).name
    if name == "all_vendors_gauge_db.csv" or name.startswith("spot_"):
        return False
    return name.endswith("_gauge_db.csv")


def resolve_output_dir(value):
    text = str(value or "").strip()
    if not text or text == DEFAULT_OUTPUT:
        return ROOT / DEFAULT_OUTPUT
    path = Path(text)
    if not path.is_absolute():
        path = ROOT / path
    return path


def merge_vendor_csvs(output_dir):
    output_dir = Path(output_dir)
    rows = []
    for path in sorted(output_dir.glob("*_gauge_db.csv")):
        if not is_full_vendor_csv(path):
            continue
        rows.extend(read_csv(path))
    write_csv(output_dir / "all_vendors_gauge_db.csv", rows)
    return rows


def dry_run(catalog_root, vendor=None, profiles=None):
    summaries = []
    profiles = profiles or {}
    for folder in list_vendors(catalog_root, vendor):
        pdfs = list_pdfs(folder)
        profile = vendor_profile(profiles, folder.name) if profiles else {}
        hints = (profile.get("gauge_symbols") or []) + (profile.get("extra_candidate_hints") or [])
        vendor_pages = 0
        vendor_candidates = 0
        vendor_vlm = 0
        print("vendor {} pdfs {}".format(folder.name, len(pdfs)), flush=True)
        for pdf in pdfs:
            started = time.perf_counter()
            summary = summarize_pdf(pdf, extra_hints=hints)
            elapsed = time.perf_counter() - started
            vendor_pages += summary["pages"]
            vendor_candidates += summary["candidates"]
            vendor_vlm += summary["vlm"]
            print(
                "  {} pages {} candidates {} vlm {} sec {:.1f}".format(
                    summary["pdf"],
                    summary["pages"],
                    summary["candidates"],
                    summary["vlm"],
                    elapsed,
                ),
                flush=True,
            )
        summaries.append({
            "vendor": folder.name,
            "pdfs": len(pdfs),
            "pages": vendor_pages,
            "candidates": vendor_candidates,
            "vlm": vendor_vlm,
        })
    print("vendor pdfs pages candidates vlm text_share", flush=True)
    total = {"pdfs": 0, "pages": 0, "candidates": 0, "vlm": 0}
    for item in summaries:
        text_share = 0.0
        if item["candidates"]:
            text_share = (item["candidates"] - item["vlm"]) / item["candidates"]
        print(
            "{} {} {} {} {} {:.2f}".format(
                item["vendor"],
                item["pdfs"],
                item["pages"],
                item["candidates"],
                item["vlm"],
                text_share,
            ),
            flush=True,
        )
        for key in total:
            total[key] += item[key]
    print(
        "TOTAL {} {} {} {} {}".format(
            len(summaries),
            total["pdfs"],
            total["pages"],
            total["candidates"],
            total["vlm"],
        ),
        flush=True,
    )
    return summaries


def parse_pages(value):
    pages = []
    for item in (value or "").split(","):
        item = item.strip()
        if not item:
            continue
        pages.append(int(item))
    return pages


def process_vendor(folder, args, profiles, output_dir=None):
    output_dir = Path(output_dir or resolve_output_dir(getattr(args, "output", "")))
    vendor = folder.name
    profile = vendor_profile(profiles, vendor)
    hints = (profile.get("gauge_symbols") or []) + (profile.get("extra_candidate_hints") or [])
    rows = []
    processed = 0
    page_times = []
    page_texts = {}
    wanted_pages = parse_pages(getattr(args, "pages", "") or "")
    pdfs = list_pdfs(folder)
    if args.pdf:
        wanted = args.pdf.lower()
        pdfs = [path for path in pdfs if wanted in path.name.lower()]
    for pdf in pdfs:
        if not wanted_pages and args.max_pages is not None and processed >= args.max_pages:
            break
        print("pdf {}".format(pdf.name), flush=True)
        remain = None if (wanted_pages or args.max_pages is None) else max(args.max_pages - processed, 0)
        if remain == 0:
            break
        for page in iter_pdf_pages(
            pdf,
            render_vlm=True,
            max_candidates=remain,
            extra_hints=hints,
            only_pages=wanted_pages or None,
        ):
            if wanted_pages and page.page_number not in wanted_pages:
                continue
            page_texts[(pdf.name, page.page_number)] = page.text
            if not page.candidate:
                if wanted_pages:
                    print(
                        "  page {} skip {}".format(page.page_number, page.skip_reason or "寸法表ではない"),
                        flush=True,
                    )
                continue
            if not wanted_pages and args.max_pages is not None and processed >= args.max_pages:
                break
            path = cache_path(ROOT / "cache", vendor, pdf.stem, page.page_number)
            cached = None if (args.force or args.refresh) else load_cache(path)
            started = time.perf_counter()
            if cached is None:
                try:
                    cached = extract_page(
                        page,
                        vendor,
                        profile,
                        args.base_url,
                        args.text_model,
                        args.vlm_model,
                    )
                except Exception as exc:
                    print("  page {} error {}".format(page.page_number, exc), flush=True)
                    continue
                save_cache(path, cached)
                source = "llm"
            else:
                source = "cache"
            elapsed = time.perf_counter() - started
            page_times.append(elapsed)
            processed += 1
            print(
                "  page {} {} rows {} sec {:.1f}".format(
                    page.page_number,
                    source,
                    len(cached.get("rows") or []),
                    elapsed,
                ),
                flush=True,
            )
            page_rows = list(cached.get("rows") or [])
            meta = cached.get("meta") or {}
            parsed_rows = catalog_rows(page.text, vendor)
            matrix_rows = expand_order_matrix(page.text)
            chosen = parsed_rows or matrix_rows
            if chosen:
                page_rows = []
                for item in chosen:
                    payload = dict(item)
                    payload["category_raw"] = meta.get("category_raw") or payload.get("category_raw") or ""
                    payload["category_id"] = meta.get("category_id") or payload.get("category_id") or ""
                    payload["model_prefix"] = ""
                    page_rows.append(payload)
            for raw in page_rows:
                raw = dict(raw)
                raw["model_raw"] = complete_order_code(raw.get("model_raw") or "", page.text, page.tables)
                if is_accessory_model(raw.get("model_raw")) or is_dimension_model(raw.get("model_raw")):
                    continue
                if str(raw.get("gauge_symbol_raw") or "").strip() in {"30", "52", ".30", ".52"}:
                    raw["gauge_symbol_raw"] = (cached.get("meta") or {}).get("gauge_symbol") or "L1"
                if not chosen:
                    table_l1 = l1_from_tables(raw.get("model_raw") or "", page.tables, page.text)
                    if table_l1 is not None:
                        raw["gauge_length"] = table_l1
                        raw["gauge_symbol_raw"] = "L1"
                normalized = normalize_row(raw, vendor, profile, pdf.name, page.page_number, page_text=page.text)
                if is_excluded_model(raw.get("model_raw"), profile) or is_excluded_model(normalized.get("model_raw"), profile):
                    continue
                rows.append(normalized)
    rows = validate_rows(rows, page_texts=page_texts)
    if wanted_pages:
        pdf_label = safe_name(Path(args.pdf).stem if args.pdf else vendor)
        out_name = "spot_{}_{}_gauge_db.csv".format(safe_name(vendor), pdf_label)
        review_name = "spot_{}_{}_needs_review.csv".format(safe_name(vendor), pdf_label)
    else:
        out_name = "{}_gauge_db.csv".format(safe_name(vendor))
        review_name = "{}_needs_review.csv".format(safe_name(vendor))
    write_csv(output_dir / out_name, rows)
    review = [row for row in rows if row.get("needs_review")]
    write_csv(output_dir / review_name, review)
    return rows, page_times


def parse_args(argv):
    parser = argparse.ArgumentParser(description="カタログ PDF からゲージライン CSV を作ります")
    parser.add_argument("--input", default=DEFAULT_INPUT, help="カタログ PDF のメーカー別フォルダ")
    parser.add_argument("--output", default="", help="CSV の出力フォルダ。省略時はプロジェクト直下の output")
    parser.add_argument("--vendor", default="")
    parser.add_argument("--pdf", default="")
    parser.add_argument("--max-pages", type=int, default=None)
    parser.add_argument("--pages", default="", help="処理するページ番号。例: 234,243,264")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--merge-only", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--base-url", default="http://localhost:11434/v1")
    parser.add_argument("--text-model", default="qwen2.5:14b")
    parser.add_argument("--vlm-model", default="qwen2.5vl:7b")
    parser.add_argument("--from-filenames", action="store_true")
    parser.add_argument("--step-dir", default=DEFAULT_STEP_DIR, help="STEP ファイルのメーカー別フォルダ")
    return parser.parse_args(argv)


def run_from_filenames(args, profiles, output_dir=None):
    step_text = str(args.step_dir or "").strip()
    if not step_text:
        print("STEP フォルダを指定してください。--step-dir で STEP フォルダを指定します。", flush=True)
        return 2
    step_root = Path(step_text)
    if not step_root.is_dir():
        print("STEP フォルダがありません: {}".format(step_root), flush=True)
        return 2
    names = select_vendors(profiles, args.vendor)
    if not names:
        print("filename_parser の対象メーカーがありません", flush=True)
        return 2
    output_dir = Path(output_dir or resolve_output_dir(getattr(args, "output", "")))
    output_dir.mkdir(parents=True, exist_ok=True)
    for name in names:
        profile = vendor_profile(profiles, name)
        folder = vendor_step_dir(step_root, name, profile)
        if not folder.is_dir():
            print("vendor {} step folder missing {}".format(name, folder), flush=True)
            continue
        rows = build_filename_rows(name, step_root, profile)
        write_csv(output_dir / "{}_gauge_db.csv".format(safe_name(name)), rows)
        summary = summarize_rows(rows)
        print(
            "vendor {vendor} rows {rows} ok {ok} needs_review {needs_review} face_mill_arbor {face_mill_arbor} tool_adapter {tool_adapter}".format(
                vendor=name,
                **summary,
            ),
            flush=True,
        )
    return 0


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    output_dir = resolve_output_dir(args.output)
    if args.merge_only:
        output_dir.mkdir(parents=True, exist_ok=True)
        rows = merge_vendor_csvs(output_dir)
        print("merged {}".format(len(rows)), flush=True)
        return 0
    profiles = load_profiles(ROOT / "config" / "vendor_profiles.yaml")
    if args.from_filenames:
        return run_from_filenames(args, profiles, output_dir)
    input_text = str(args.input or "").strip()
    if not input_text:
        print("入力フォルダを指定してください。--input でカタログフォルダを指定します。", flush=True)
        return 2
    catalog_root = Path(input_text)
    if not catalog_root.is_dir():
        print("入力フォルダがありません: {}".format(catalog_root), flush=True)
        return 2
    if args.dry_run:
        dry_run(catalog_root, args.vendor or None, profiles)
        return 0
    folders = list_vendors(catalog_root, args.vendor or None)
    if not folders:
        print("対象メーカーがありません", flush=True)
        return 2
    output_dir.mkdir(parents=True, exist_ok=True)
    for folder in folders:
        rows, page_times = process_vendor(folder, args, profiles, output_dir)
        review = sum(1 for row in rows if row.get("needs_review"))
        mean_sec = sum(page_times) / len(page_times) if page_times else 0.0
        print(
            "vendor {} rows {} needs_review {} pages {} sec_per_page {:.1f}".format(
                folder.name,
                len(rows),
                review,
                len(page_times),
                mean_sec,
            ),
            flush=True,
        )
    if not parse_pages(args.pages):
        merge_vendor_csvs(output_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
