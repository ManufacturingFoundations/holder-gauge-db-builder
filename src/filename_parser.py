# STEP ファイル名からゲージ長と種別を読み、ゲージライン CSV の行にする。

from __future__ import annotations

import re
from pathlib import Path

from normalize import model_norm, parse_shank

STEP_SUFFIXES = {".stp", ".step"}
GAUGE_MIN_MM = 15.0
GAUGE_MAX_MM = 500.0
VENDOR_ORDER = [
    "BIG",
    "NIKKEN",
    "NTTOOL",
    "SHOWA TOOL",
    "YUKIWA",
    "MariTool",
    "ISCAR",
    "Tungaloy",
    "Kennametal",
]


def enabled_vendors(profiles):
    vendors = (profiles or {}).get("vendors") or {}
    names = []
    for name in VENDOR_ORDER:
        parser = ((vendors.get(name) or {}).get("filename_parser") or {})
        if parser.get("enabled"):
            names.append(name)
    for name, cfg in vendors.items():
        if name in names:
            continue
        parser = ((cfg or {}).get("filename_parser") or {})
        if parser.get("enabled"):
            names.append(name)
    return names


def select_vendors(profiles, vendor):
    names = enabled_vendors(profiles)
    if not vendor:
        return names
    wanted = vendor.strip().lower()
    return [
        name for name in names
        if name.lower() == wanted or name.replace(" ", "_").lower() == wanted
    ]


def vendor_step_dir(step_root, vendor, profile):
    parser = (profile or {}).get("filename_parser") or {}
    folder_name = parser.get("step_folder") or vendor
    return Path(step_root) / str(folder_name)


def _parser_config(profile):
    return (profile or {}).get("filename_parser") or {}


def strip_noise(text, patterns):
    current = text or ""
    compiled = [re.compile(pattern, re.IGNORECASE) for pattern in patterns or [] if pattern]
    for _ in range(8):
        updated = current
        for pattern in compiled:
            updated = pattern.sub("", updated)
        if updated == current:
            break
        current = updated
    return current


def _as_float(token):
    try:
        return float(token)
    except (TypeError, ValueError):
        return None


def match_gauge(text, spec):
    matched = re.search(spec.get("regex") or "", text or "", re.IGNORECASE)
    if not matched:
        return None
    token = matched.group(1)
    number = _as_float(token)
    if number is None:
        return None
    scale = float(spec.get("scale") or 1)
    unit = str(spec.get("unit") or "mm").strip().lower()
    if unit == "auto":
        has_dot = "." in token
        if spec.get("inch_if_dot_and_le") is not None:
            limit = float(spec.get("inch_if_dot_and_le"))
            unit = "inch" if has_dot and number <= limit else "mm"
        elif spec.get("inch_if_dot_or_le") is not None:
            limit = float(spec.get("inch_if_dot_or_le"))
            unit = "inch" if has_dot or number <= limit else "mm"
        else:
            unit = "mm"
    scaled = number * scale
    inch_max = spec.get("inch_max")
    if unit == "inch" and inch_max is not None and scaled > float(inch_max):
        return None
    mm = scaled * 25.4 if unit == "inch" else scaled
    return round(mm, 3), unit


def extract_gauge(text, patterns):
    for spec in patterns or []:
        found = match_gauge(text, spec)
        if found:
            return found
    return None


def classify_filename(stem, rules):
    text = stem or ""
    for rule in rules or []:
        category_id = rule.get("category_id") or "other"
        for pattern in rule.get("patterns") or []:
            if pattern and re.search(pattern, text, re.IGNORECASE):
                return category_id
    return "other"


def _blank_row(vendor, stem):
    family, size = parse_shank(stem)
    return {
        "vendor": vendor,
        "model_raw": stem,
        "model_norm": model_norm(stem),
        "shank_family": family,
        "shank_size": size,
        "category_id": "other",
        "category_raw": "other",
        "gauge_length_mm": "",
        "gauge_symbol_raw": "",
        "unit_raw": "",
        "confidence": 0.0,
        "needs_review": True,
        "review_reason": "filename_parse_failed",
        "source_pdf": "filename",
        "source_page": "",
    }


def parse_filename(stem, vendor, profile):
    config = _parser_config(profile)
    row = _blank_row(vendor, stem)
    category_id = classify_filename(stem, config.get("category_rules"))
    row["category_id"] = category_id
    row["category_raw"] = category_id
    stripped = strip_noise(stem, config.get("strip_patterns"))
    found = extract_gauge(stripped, config.get("gauge_patterns"))
    if not found:
        return row
    mm, unit = found
    low = float(config.get("gauge_min_mm", GAUGE_MIN_MM))
    high = float(config.get("gauge_max_mm", GAUGE_MAX_MM))
    row["gauge_length_mm"] = mm
    row["gauge_symbol_raw"] = "L"
    row["unit_raw"] = unit
    row["confidence"] = 1.0
    if mm < low or mm > high:
        row["needs_review"] = True
        row["review_reason"] = "gauge_out_of_range"
        return row
    row["needs_review"] = False
    row["review_reason"] = ""
    return row


def iter_step_files(folder):
    folder = Path(folder)
    if not folder.is_dir():
        return []
    paths = [
        path for path in folder.rglob("*")
        if path.is_file() and path.suffix.lower() in STEP_SUFFIXES
    ]
    paths.sort(key=lambda path: str(path).lower())
    return paths


def build_filename_rows(vendor, step_root, profile):
    folder = vendor_step_dir(step_root, vendor, profile)
    rows = []
    seen = set()
    for path in iter_step_files(folder):
        key = path.stem.lower()
        if key in seen:
            continue
        seen.add(key)
        rows.append(parse_filename(path.stem, vendor, profile))
    return rows


def summarize_rows(rows):
    return {
        "rows": len(rows),
        "ok": sum(1 for row in rows if not row.get("needs_review")),
        "needs_review": sum(1 for row in rows if row.get("needs_review")),
        "face_mill_arbor": sum(1 for row in rows if row.get("category_id") == "face_mill_arbor"),
        "tool_adapter": sum(1 for row in rows if row.get("category_id") == "tool_adapter"),
    }
