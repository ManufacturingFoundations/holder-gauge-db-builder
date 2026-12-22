# 抽出したゲージ長を、型番中の長さや異常値と突き合わせる。

from __future__ import annotations

import re
from collections import defaultdict

LENGTH_RE = re.compile(r"(?:^|[-_])(\d{2,3})(?:[A-Z])?$")


def model_length_hint(model_raw):
    text = (model_raw or "").strip().upper()
    matched = LENGTH_RE.search(text.replace(" ", ""))
    if not matched:
        return None
    value = int(matched.group(1))
    if 20 <= value <= 600:
        return value
    return None


def _add_reason(row, reason):
    row["needs_review"] = True
    current = row.get("review_reason") or ""
    if reason not in current.split(" / "):
        row["review_reason"] = reason if not current else current + " / " + reason


CONCAT_RE = re.compile(
    r"([A-Za-z]\d{2}\.\d{3,}).*\1|([A-Za-z]\d{4}[A-Za-z]).*\2|(\d{4}\.).*\3",
    re.IGNORECASE,
)
SYMBOL_BAD_RE = re.compile(r"^\.\d+$|^\d+(?:[.,]\d+)?$")


def _page_text_for(row, page_texts):
    if not page_texts:
        return ""
    key = (str(row.get("source_pdf") or ""), int(row.get("source_page") or 0))
    return page_texts.get(key) or page_texts.get((key[0], str(key[1]))) or ""


def _normalize_lookup(text):
    compact = (text or "").replace(",", ".")
    compact = re.sub(r"\s+", "", compact)
    return compact.upper()


def _number_candidates(value):
    value = float(value)
    return {
        "{:.0f}".format(value) if abs(value - round(value)) < 1e-9 else "",
        "{:.1f}".format(value).rstrip("0").rstrip("."),
        "{:.2f}".format(value).rstrip("0").rstrip("."),
        "{:.3f}".format(value).rstrip("0").rstrip("."),
        str(value).rstrip("0").rstrip("."),
    }


def _candidates_in_text(candidates, page_text):
    lookup = _normalize_lookup(page_text)
    lookup_comma = (page_text or "").replace(".", ",")
    lookup_comma = re.sub(r"\s+", "", lookup_comma).upper()
    for item in candidates:
        if not item:
            continue
        token = item.upper()
        if token in lookup or token.replace(".", ",") in lookup_comma:
            return True
    return False


def _gauge_in_text(gauge, page_text, unit_raw="mm"):
    if gauge in (None, "") or not page_text:
        return True
    value = float(gauge)
    unit = str(unit_raw or "mm").strip().lower()
    if unit in ("inch", "in", "インチ", '"'):
        inch = value / 25.4
        candidates = _number_candidates(inch)
        candidates.update(_number_candidates(round(inch, 2)))
        candidates.update(_number_candidates(round(inch, 3)))
        if _candidates_in_text(candidates, page_text):
            return True
    return _candidates_in_text(_number_candidates(value), page_text)


def _model_in_text(model_raw, page_text):
    if not page_text:
        return True
    lookup = _normalize_lookup(page_text)
    model = _normalize_lookup(model_raw)
    if model and model in lookup:
        return True
    parts = [part for part in re.split(r"[^A-Z0-9]+", (model_raw or "").upper()) if part]
    significant = [part for part in parts if len(part) >= 3]
    if not significant:
        return False
    if significant[-1] not in lookup and significant[0] not in lookup:
        return False
    suffix = parts[-1]
    if len(parts) >= 3 and suffix and suffix not in lookup:
        return False
    return True


def looks_concatenated_model(model_raw):
    compact = re.sub(r"\s+", "", model_raw or "")
    if CONCAT_RE.search(compact):
        return True
    # A40.140A40.147 や 40.30040.305 のように注文番号が途中で再開している
    if re.search(r"[A-Za-z]\d{2}\.\d{2,}[A-Za-z]\d{2}\.", compact):
        return True
    if re.search(r"\d{2}\.\d{3}\d{2}\.\d{3}", compact):
        return True
    # F3101I51F3101I53 のように同じベース番号が繰り返されている
    stems = re.findall(r"[A-Za-z]\d{4}", compact.upper())
    if any(stems.count(stem) >= 2 for stem in set(stems)):
        return True
    matched = re.search(r"([A-Za-z]\d{2}\.\d{2,})", compact)
    if matched and compact.upper().count(matched.group(1).upper()) >= 2:
        return True
    return False


def validate_rows(rows, page_texts=None):
    by_model = defaultdict(list)
    for row in rows:
        gauge = row.get("gauge_length_mm")
        if gauge in (None, ""):
            _add_reason(row, "ゲージ長が空")
            continue
        gauge = float(gauge)
        row["gauge_length_mm"] = gauge
        if gauge < 10.0 or gauge > 600.0:
            _add_reason(row, "ゲージ長が範囲外")
        hint = model_length_hint(row.get("model_raw"))
        if hint is not None and abs(gauge - hint) > 2.0 and abs(gauge - hint) / max(hint, 1) > 0.08:
            _add_reason(row, "型番の長さ数字と不一致")
        if not row.get("model_norm"):
            _add_reason(row, "型番が空")
        model_raw = row.get("model_raw") or ""
        if "," in model_raw or len(model_raw) > 40:
            _add_reason(row, "型番が1件に分かれていない")
        if "..." in model_raw or "…" in model_raw:
            _add_reason(row, "型番が省略表記のまま")
        if re.fullmatch(r"(?:\d{2}|[A-Za-z]\d{2})\.\d{3}", model_raw.strip()):
            _add_reason(row, "型番サフィックスが欠けている")
        if looks_concatenated_model(model_raw):
            _add_reason(row, "型番連結の疑い")
        symbol = str(row.get("gauge_symbol_raw") or "").strip()
        if symbol and SYMBOL_BAD_RE.match(symbol):
            _add_reason(row, "ゲージ記号が不自然")
        page_text = _page_text_for(row, page_texts)
        if page_text:
            if not _gauge_in_text(gauge, page_text, row.get("unit_raw")):
                _add_reason(row, "PDF原文にゲージ長が見当たらない")
            if not _model_in_text(model_raw, page_text):
                _add_reason(row, "PDF原文に型番が見当たらない")
        unit_raw = str(row.get("unit_raw") or "mm").strip().lower()
        if unit_raw in ("mm", "") and round(gauge * 100, 6) != round(gauge * 100):
            _add_reason(row, "mm単位で不自然な小数桁")
        if not row.get("shank_family"):
            _add_reason(row, "シャンク規格が不明")
        by_model[row.get("model_norm")].append(row)

    for model, group in by_model.items():
        if not model:
            continue
        comparable = []
        for item in group:
            if item.get("gauge_length_mm") in (None, ""):
                continue
            gauge = float(item["gauge_length_mm"])
            reason = item.get("review_reason") or ""
            if "ゲージ長が範囲外" in reason or gauge < 10.0 or gauge > 600.0:
                continue
            comparable.append(item)
        values = sorted({round(float(item["gauge_length_mm"]), 3) for item in comparable})
        if len(values) >= 2 and (values[-1] - values[0]) > 1.0:
            for item in comparable:
                _add_reason(item, "同一型番でゲージ長が矛盾")
    return rows
