# 型番・シャンク・ゲージ長・カテゴリの表記ゆれをそろえる。

from __future__ import annotations

import re
from pathlib import Path

import yaml

CATEGORY_IDS = [
    "face_mill_arbor",
    "hydro_chuck",
    "shrink_fit",
    "collet_chuck",
    "milling_chuck",
    "drill_chuck",
    "side_lock",
    "tap_holder",
    "boring_holder",
    "extension_reducer",
    "tool_adapter",
    "other",
]

SHANK_PATTERNS = [
    ("BBT", re.compile(r"\bBBT\s*-?\s*(\d{2})", re.IGNORECASE)),
    ("BT", re.compile(r"\bBT\s*-?\s*P?\s*(\d{2})", re.IGNORECASE)),
    ("CAT", re.compile(r"\bCAT\s*-?\s*(\d{2})", re.IGNORECASE)),
    ("NBT", re.compile(r"\bNBT\s*-?\s*(\d{2})", re.IGNORECASE)),
    ("HSK", re.compile(r"\bHSK\s*-?\s*([EF]\d{2})\b", re.IGNORECASE)),
    ("HSK", re.compile(r"\bHSK\s*-?\s*([A-Z]?\d{2,3})", re.IGNORECASE)),
    ("HSK", re.compile(r"\bA(10|32|40|50|63|80|100|125)(?:\.|-|$)", re.IGNORECASE)),
    ("HSK", re.compile(r"\b([EF])(25|32|40|50|63)\.\d{3}", re.IGNORECASE)),
    ("CAPTO", re.compile(r"\b(?:CAPTO|C)\s*-?\s*(3|4|5|6|8|10)\b", re.IGNORECASE)),
    ("KM", re.compile(r"\bKM\s*-?\s*(\d{2,3})", re.IGNORECASE)),
    ("NT", re.compile(r"\bNT\s*-?\s*(\d{2})", re.IGNORECASE)),
    ("UTS", re.compile(r"\bUTS\s*-?\s*(\d{3,4})", re.IGNORECASE)),
    ("SK", re.compile(r"\bSK\s*-?\s*(30|40|50)\b", re.IGNORECASE)),
    ("SK", re.compile(r"\bDV\s*-?\s*(40|50)\b", re.IGNORECASE)),
    ("PSC", re.compile(r"\bPSC\s*-?\s*(\d{2})\b", re.IGNORECASE)),
    ("SK", re.compile(r"\b(30|40|50)\.\d{3}(?:\.|\b)", re.IGNORECASE)),
    ("CAPTO", re.compile(r"\bCC(3|4|5|6|8|10)\b", re.IGNORECASE)),
]
CAPTO_TO_PSC = {"3": "32", "4": "40", "5": "50", "6": "63", "8": "80", "10": "80"}


def load_profiles(path):
    with Path(path).open(encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return list(value)
    return [value]


def vendor_profile(profiles, vendor):
    defaults = dict(profiles.get("defaults") or {})
    specific = dict((profiles.get("vendors") or {}).get(vendor) or {})
    merged = defaults
    merged.update(specific)
    for key in ("gauge_symbols", "extra_candidate_hints", "exclude_model_patterns"):
        merged[key] = list(dict.fromkeys(_as_list(defaults.get(key)) + _as_list(specific.get(key))))
    notes = []
    for source in (defaults, specific):
        notes.extend(_as_list(source.get("prompt_notes")))
    merged["prompt_notes"] = notes
    return merged


def is_excluded_model(model, profile):
    text = (model or "").strip()
    if not text:
        return False
    for pattern in profile.get("exclude_model_patterns") or []:
        if pattern and re.search(pattern, text, re.IGNORECASE):
            return True
    return False


def series_category_id(category_raw, model, profile):
    raw = "{} {}".format(category_raw or "", model or "")
    series = profile.get("series_category") or {}
    for name, category_id in series.items():
        if name and name.lower() in raw.lower() and category_id in CATEGORY_IDS:
            return category_id
    return ""


def model_norm(model):
    text = (model or "").upper()
    return re.sub(r"[\s\-_.／/]", "", text)


def prepare_shank_text(text):
    source = text or ""
    source = re.sub(
        r"(?:(?<![A-Za-z0-9])(?:[A-Za-z0-9]\s+){1,}[A-Za-z0-9](?![A-Za-z0-9]))",
        lambda matched: matched.group(0).replace(" ", ""),
        source,
    )
    source = re.sub(r"\bBT\s*3O\b", "BT30", source, flags=re.IGNORECASE)
    source = re.sub(r"\bBT\s*-?\s*P\s*(\d{2})\b", r"BT\1", source, flags=re.IGNORECASE)
    return source


def parse_shank(text):
    source = prepare_shank_text(text)
    for family, pattern in SHANK_PATTERNS:
        matched = pattern.search(source)
        if matched:
            if pattern.groups >= 2 and matched.lastindex and matched.lastindex >= 2:
                size = (matched.group(1) + matched.group(2)).upper()
            else:
                size = matched.group(1).upper()
            if family == "HSK":
                if re.fullmatch(r"[EF]\d{2}", size):
                    return family, size
                size = re.sub(r"^[A-Z]", "", size) or size
                if size == "10":
                    size = "100"
            return family, size
    return "", ""


def to_mm(value, unit):
    if value is None or value == "":
        return None
    number = float(value)
    unit_text = (unit or "mm").strip().lower()
    if unit_text in ("inch", "in", "インチ", '"'):
        return round(number * 25.4, 3)
    return round(number, 3)


def map_category(category_raw, model, profile):
    raw = "{} {}".format(category_raw or "", model or "")
    series = profile.get("series_category") or {}
    for name, category_id in series.items():
        if name.lower() in raw.lower():
            return category_id
    keywords = profile.get("category_keywords") or {}
    for category_id in CATEGORY_IDS:
        for word in keywords.get(category_id) or []:
            if word and word.lower() in raw.lower():
                return category_id
    if category_raw in CATEGORY_IDS:
        return category_raw
    return "other"


def _looks_complete_model(model):
    text = (model or "").strip()
    if not text:
        return False
    if parse_shank(text)[0]:
        return True
    if not text.startswith(".") and text.count(".") >= 2:
        return True
    if re.match(r"^[A-Za-z]\d{3,}", text):
        return True
    if re.match(r"^\d{4}\.\d+", text):
        return True
    if re.match(r"^\d{2}\.\d{3}", text):
        return True
    return False


def restore_model(model, prefix):
    model = (model or "").strip()
    prefix = (prefix or "").strip()
    if not model:
        return ""
    if not prefix or model.upper().startswith(prefix.upper()):
        return model
    # 完成した型番には連結しない。ドット始まりと短い省略サフィックスだけ戻す。
    if _looks_complete_model(model):
        return model
    if model.startswith(".") or model.startswith("-") or model.startswith("/"):
        if prefix.endswith(".") and model.startswith("."):
            return prefix + model[1:]
        return prefix + model
    if re.match(r"^[A-Za-z]{1,3}\d", model) and len(model) <= 16:
        return prefix + model
    return model


def _order_keys(model):
    text = (model or "").strip()
    keys = {text, model_norm(text)}
    if "-" in text:
        keys.add(text.split("-")[-1])
        keys.add(model_norm(text.split("-")[-1]))
    return {key for key in keys if key}


BASE_ORDER_RE = re.compile(
    r"^((?:\d{2}|[A-Za-z]\d{2})\.\d{3})(?:\.\.\.|…)?$"
)
SUFFIX_TOKEN_RE = re.compile(r"^\.\d{2}(?:\.\d+)?$")
EMPTY_CELL_RE = re.compile(r"^[—–−\-]+$")
GAUGE_VALUE_RE = re.compile(r"^\d+(?:[.,]\d+)?$")
ORDER_CODE_RE = re.compile(
    r"\b(?:F\d{4}[A-Z]\d{2}(?:\.\d+)+|\d{4}\.\d{6}|[A-Za-z]?\d{2}\.\d{3}(?:\.\d+)*)\b",
    re.IGNORECASE,
)


def _line_tokens(line):
    return [token for token in re.split(r"[\s\t]+", (line or "").strip()) if token]


def _is_empty_cell(token):
    return bool(EMPTY_CELL_RE.match(token or ""))


def expand_order_matrix(page_text):
    text = (page_text or "").split("[tables]")[0]
    lines = text.splitlines()
    rows = []
    diameters = []
    index = 0
    while index < len(lines):
        line = lines[index]
        tokens = _line_tokens(line)
        joined = " ".join(tokens)
        if re.search(r"(Ø\s*D1|Clamping|締め付け)", joined, re.IGNORECASE):
            collected = []
            look = index + 1
            while look < len(lines):
                next_tokens = _line_tokens(lines[look])
                if not next_tokens:
                    look += 1
                    continue
                if all(re.fullmatch(r"\d{2}", token) for token in next_tokens):
                    collected.extend(next_tokens)
                    look += 1
                    continue
                break
            if len(collected) >= 3:
                diameters = collected
            index += 1
            continue
        if re.search(r"(Length\s*A|長さ\s*/\s*Length\s*A|ゲージ)", joined, re.IGNORECASE):
            gauges = []
            look = index + 1
            while look < len(lines):
                next_tokens = _line_tokens(lines[look])
                if not next_tokens:
                    look += 1
                    continue
                if re.search(r"(Order\s*No|注文番号|Bestell)", " ".join(next_tokens), re.IGNORECASE):
                    break
                if re.search(r"(Length\s*A|Clamping|締め付け|Ø\s*D[123]|Accessories|別売り)", " ".join(next_tokens), re.IGNORECASE):
                    break
                useful = [token for token in next_tokens if GAUGE_VALUE_RE.match(token) or _is_empty_cell(token)]
                if useful and len(useful) == len(next_tokens):
                    gauges.extend(useful)
                    look += 1
                    continue
                if useful and all(GAUGE_VALUE_RE.match(token) or _is_empty_cell(token) for token in useful):
                    # 行末に注記が付く場合でも、先頭の寸法だけ拾う
                    if next_tokens[0] and (GAUGE_VALUE_RE.match(next_tokens[0]) or _is_empty_cell(next_tokens[0])):
                        gauges.extend(useful)
                        look += 1
                        continue
                look += 1
                if gauges and not useful:
                    break
            order_index = look
            base = ""
            suffixes = []
            while order_index < len(lines):
                order_tokens = _line_tokens(lines[order_index])
                if not order_tokens:
                    order_index += 1
                    continue
                if not base:
                    for token in order_tokens:
                        matched = BASE_ORDER_RE.match(token)
                        if matched:
                            base = matched.group(1)
                            break
                    order_index += 1
                    continue
                suffix_tokens = [token for token in order_tokens if SUFFIX_TOKEN_RE.match(token)]
                if suffix_tokens:
                    suffixes.extend(suffix_tokens)
                    order_index += 1
                    continue
                break
            if base and gauges and suffixes:
                nonempty = [value for value in gauges if not _is_empty_cell(value)]
                paired = []
                if len(suffixes) == len(gauges):
                    paired = [
                        (suffix, gauge)
                        for suffix, gauge in zip(suffixes, gauges)
                        if not _is_empty_cell(gauge)
                    ]
                elif len(suffixes) == len(nonempty):
                    paired = list(zip(suffixes, nonempty))
                elif diameters and len(gauges) == len(diameters) and len(suffixes) == len(diameters):
                    paired = [
                        (suffix, gauge)
                        for suffix, gauge in zip(suffixes, gauges)
                        if not _is_empty_cell(gauge)
                    ]
                for suffix, gauge in paired:
                    rows.append({
                        "model_raw": base + suffix,
                        "shank_raw": "",
                        "gauge_length": float(gauge.replace(",", ".")),
                        "gauge_symbol_raw": "A",
                        "unit_raw": "mm",
                        "confidence": 1.0,
                    })
            index = max(order_index, index + 1)
            continue
        index += 1
    return rows


def complete_order_code(model, page_text="", tables=None):
    raw = (model or "").strip()
    if not raw:
        return raw
    prefix = ""
    body = raw
    matched = re.match(r"^((?:BBT|BT|SK|CAT|HSK(?:-?A)?|A)\d{2,3}-)(.+)$", raw, re.IGNORECASE)
    if matched:
        prefix, body = matched.group(1), matched.group(2)
    source = page_text or ""
    if tables:
        table_bits = []
        for table in tables:
            for row in table or []:
                table_bits.extend("" if cell is None else str(cell) for cell in row)
        source = source + "\n" + "\n".join(table_bits)
    codes = []
    for found in ORDER_CODE_RE.findall(source):
        code = found.strip()
        if code and code not in codes:
            codes.append(code)
    if body in codes:
        return prefix + body
    longer = [code for code in codes if code.startswith(body + ".")]
    unique = list(dict.fromkeys(longer))
    if len(unique) == 1:
        return prefix + unique[0]
    if len(unique) > 1:
        unique.sort(key=len)
        shortest = unique[0]
        if all(item.startswith(shortest) for item in unique):
            return prefix + shortest
    return raw


def l1_from_tables(model, tables, page_text=""):
    source = page_text or ""
    if "L1" not in source or "L3" not in source:
        return None
    keys = _order_keys(model)
    if not keys:
        return None
    number_re = re.compile(r"\d+(?:[.,]\d+)?")
    for table in tables or []:
        for row in table or []:
            cells = [("" if cell is None else str(cell).replace("\n", " ").strip()) for cell in row]
            joined = " ".join(cells)
            joined_norm = model_norm(joined)
            if not any(model_norm(key) in joined_norm or key in joined for key in keys):
                continue
            order_index = None
            for index, cell in enumerate(cells):
                cell_norm = model_norm(cell)
                if any(model_norm(key) and model_norm(key) in cell_norm for key in keys):
                    order_index = index
                    break
            search_cells = cells[:order_index] if order_index is not None else cells
            numbers = []
            for cell in search_cells:
                cleaned = re.sub(r"(?<=\d)\s*[1-9]\)", "", cell)
                numbers.extend(number_re.findall(cleaned))
            if numbers:
                return float(numbers[-1].replace(",", "."))
    return None


def normalize_row(row, vendor, profile, source_pdf, source_page, page_text=""):
    model_raw = restore_model(row.get("model_raw") or row.get("model") or "", row.get("model_prefix") or "")
    model_raw = complete_order_code(model_raw, page_text)
    row_family, row_size = parse_shank(row.get("shank_raw") or "")
    model_family, model_size = parse_shank(model_raw)
    page_family, page_size = parse_shank(page_text or "")
    category_family, category_size = parse_shank(row.get("category_raw") or "")
    near_family, near_size = ("", "")
    if page_text:
        from catalog_extract import shank_near_model
        near_family, near_size = shank_near_model(page_text, model_raw)
    family, size = "", ""
    for candidate_family, candidate_size in (
        (near_family, near_size),
        (row_family, row_size),
        (model_family, model_size),
        (page_family, page_size),
        (category_family, category_size),
    ):
        if candidate_family and candidate_size:
            family, size = candidate_family, candidate_size
            break
    page_text_norm = prepare_shank_text(page_text or "")
    if re.search(r"\bPSC\b", page_text_norm, re.IGNORECASE) or re.search(r"\bCC\d", model_raw or ""):
        if family == "CAPTO":
            family, size = "PSC", CAPTO_TO_PSC.get(size, size)
        if near_family == "PSC":
            family, size = near_family, near_size
        elif row_family == "PSC":
            family, size = row_family, row_size
    # ページ先頭の PSC だけで、行ごとの PSC40/50/80 を PSC63 にしない。
    if family == "PSC" and near_family == "PSC" and near_size:
        size = near_size
    model_family, _model_size = parse_shank(model_raw)
    if family and not model_family:
        shank_source = " ".join(
            part for part in (row.get("shank_raw") or "", model_raw, row.get("category_raw") or "", page_text or "") if part
        )
        if family == "HSK" and re.fullmatch(r"[EF]\d{2}", size or ""):
            token = "HSK-" + size
        elif family == "HSK" and re.search(r"\bA" + re.escape(size) + r"\b", shank_source):
            token = "A" + size
        else:
            token = family + size
        if token and not model_raw.upper().startswith(token.upper()):
            model_raw = token + "-" + model_raw
    unit_raw = row.get("unit_raw") or row.get("unit") or profile.get("unit") or "mm"
    gauge = row.get("gauge_length")
    if gauge is None:
        gauge = row.get("gauge_length_mm")
    gauge_mm = to_mm(gauge, unit_raw) if gauge not in (None, "") else None
    category_raw = row.get("category_raw") or ""
    series_id = series_category_id(category_raw, model_raw, profile)
    if series_id:
        category_id = series_id
    else:
        category_id = row.get("category_id") if row.get("category_id") in CATEGORY_IDS else ""
        mapped = map_category(category_raw, model_raw, profile)
        raw_text = "{} {}".format(category_raw or "", model_raw or "")
        if re.search(r"(コレット|COLLET)", raw_text, re.IGNORECASE) and not re.search(r"(シュリンク|SHRINK)", raw_text, re.IGNORECASE):
            category_id = "collet_chuck"
        elif not category_id or category_id == "other":
            category_id = mapped
        elif mapped == "collet_chuck" and category_id == "shrink_fit":
            category_id = "collet_chuck"
    vendor_label = profile.get("vendor_label") or vendor
    return {
        "vendor": vendor_label,
        "model_raw": model_raw,
        "model_norm": model_norm(model_raw),
        "shank_family": family,
        "shank_size": size,
        "category_id": category_id,
        "category_raw": category_raw,
        "gauge_length_mm": gauge_mm,
        "gauge_symbol_raw": row.get("gauge_symbol_raw") or row.get("gauge_symbol") or "",
        "unit_raw": unit_raw,
        "confidence": row.get("confidence") if row.get("confidence") is not None else "",
        "needs_review": False,
        "review_reason": "",
        "source_pdf": source_pdf,
        "source_page": source_page,
    }
