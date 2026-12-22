# カタログ PDF からページ本文と表を取り、寸法表らしいページだけを残す。

from __future__ import annotations

import gc
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

import fitz
import pdfplumber

logging.getLogger("pdfminer").setLevel(logging.ERROR)
fitz.TOOLS.mupdf_display_errors(False)

SHANK_RE = re.compile(
    r"\b(?:BBT|BT|CAT|NBT|NT|UTS|AHO)\s*-?\s*(?:P\s*)?\d{2}"
    r"|\bHSK\s*-?\s*[A-Z]?\d{2,3}"
    r"|\b(?:CAPTO|KM)\s*-?\s*\d{1,3}"
    r"|\bC(?:10|[3-9])\b"
    r"|\bA(?:10|32|40|50|63|80|100|125)\b"
    r"|\b[EF](?:25|32|40|50|63)\b"
    r"|\bSK\s*-?\s*(?:30|40|50)\b"
    r"|\bDV\s*-?\s*(?:40|50)\b"
    r"|\bPSC\s*-?\s*\d{2}\b"
    r"|\bMAS\s*-?\s*BT\b"
    r"|\bDIN\s*69871\b",
    re.IGNORECASE,
)
GAUGE_WORD_RE = re.compile(r"(ゲージ|gauge|突出|突き出し|\bL1\b|\bLF\b|\bLPR\b|\bG\.?L\.?\b)", re.IGNORECASE)
NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
SKIP_WORD_RE = re.compile(r"(目次|contents|index|はじめに|安全上の注意|ご使用上の注意)", re.IGNORECASE)
TABLE_HINT_RE = re.compile(
    r"(型番|Model|ゲージ|gauge|\bL\s*1\b|\bLF\b|\bLPR\b|Order No|Order code|Bestell-Nr|Bestell-Code|Art\.-Nr|Part No|\bGage\b|DIN 69871|HSK-A|注文番号|Length\s*A)",
    re.IGNORECASE,
)
ORDER_CODE_RE = re.compile(r"\b(?:\d{4}\.\d{5,6}|[A-Z]?\d{2}(?:P)?\.\d{3}|CC\d\.\d{3}|F\d{4}[A-Z0-9]*\.\d+)\b", re.IGNORECASE)
OVERVIEW_RE = re.compile(r"(一覧|Übersicht|Summary Clamping|製品一覧)", re.IGNORECASE)
ACCESSORY_PAGE_RE = re.compile(
    r"(シュリンクフィット\s*エクステンション|SHRINK\s*FIT\s*EXTEN|"
    r"サイドカッター\s*アーバー|SAW\s*BLADE\s*HOLDER|"
    r"砥石用アダプター|Grinding Technology)",
    re.IGNORECASE,
)
NON_HOLDER_PAGE_RE = re.compile(
    r"(HAIMER\s*MILL|HAIMERMILL|バランシング技術|Balancing Technology|"
    r"他のホルダーとの比較|compared to other clamping systems|"
    r"FPC\s*アクセサリ|FPC Accessories|"
    r"アダプタシャンク|Adapter Shanks|クーラントチューブ\s*·\s*Coolant Tubes|Coolant Tubes)",
    re.IGNORECASE,
)
TOC_HEAD_RE = re.compile(r"(目次|CONTENTS|INDEX|索引)", re.IGNORECASE)
LEGEND_HEAD_RE = re.compile(
    r"(型番の読み方|型番の呼び方|型番表示|呼び方|命名規則|How to [Oo]rder|How to [Rr]ead|"
    r"Nomenclature|Designation [Ss]ystem|記号の説明|記号説明|凡例)",
    re.IGNORECASE,
)
PAGE_NUMBER_RE = re.compile(r"(?<![\d.])(\d{1,3})(?![\d.])")
GAUGE_TABLE_RE = re.compile(
    r"(Length\s*A|ゲージ長|\bL1\b|\bLF\b|\bLPR\b|注文番号|Order\s*No|Order\s*code)",
    re.IGNORECASE,
)


@dataclass
class PageExtract:
    pdf_path: str
    page_index: int
    text: str
    tables: list = field(default_factory=list)
    candidate: bool = False
    needs_vlm: bool = False
    skip_reason: str = ""
    image_png: bytes | None = None

    @property
    def page_number(self):
        return self.page_index + 1


def list_pdfs(vendor_dir):
    vendor_dir = Path(vendor_dir)
    files = [
        path for path in vendor_dir.rglob("*")
        if path.is_file() and path.suffix.lower() == ".pdf"
    ]
    files.sort(key=lambda path: str(path).lower())
    return files


def list_vendors(catalog_root, vendor=None):
    catalog_root = Path(catalog_root)
    folders = [path for path in catalog_root.iterdir() if path.is_dir()]
    folders.sort(key=lambda path: path.name.lower())
    if vendor:
        wanted = vendor.strip().lower()
        folders = [path for path in folders if path.name.lower() == wanted]
    return folders


def _numeric_density(text):
    if not text:
        return 0.0
    numbers = NUMBER_RE.findall(text)
    return len(numbers) / max(len(text), 1) * 100.0


def pdf_looks_scanned(doc, sample=12):
    limit = min(doc.page_count, sample)
    if limit <= 0:
        return False
    sparse = 0
    for index in range(limit):
        text = extract_page_text(doc.load_page(index))
        if not text.strip():
            text = doc.load_page(index).get_text("text") or ""
        if len(text.strip()) < 40:
            sparse += 1
    return sparse >= max(3, (limit + 1) // 2)


def squeeze_spaced_alnum(text):
    source = text or ""
    squeezed = re.sub(
        r"(?:(?<![A-Za-z0-9])(?:[A-Za-z0-9]\s+){1,}[A-Za-z0-9](?![A-Za-z0-9]))",
        lambda matched: matched.group(0).replace(" ", ""),
        source,
    )
    squeezed = re.sub(r"([A-Za-z0-9])\s*-\s*([A-Za-z0-9])", r"\1-\2", squeezed)
    squeezed = re.sub(r"([A-Za-z]\d)\s+(\d)\b", r"\1\2", squeezed)
    return squeezed


def strip_footnote_markers(text):
    source = text or ""
    # 数値の直後に空白付きで残った脚注だけを落とす。501 のような実寸は触らない。
    cleaned = re.sub(r"(?<=\d)\s+[1-9]\d?\)", "", source)
    # 脚注説明があるページだけ、801) のように合体したマーカーを外す。69871) は触らない。
    if re.search(r"(?m)^\s*[1-9]\d?\)\s+\S", cleaned):
        cleaned = re.sub(r"(?<!\d)(\d{2,3})[1-9]\)", r"\1", cleaned)
    return cleaned


def extract_page_text(page):
    data = page.get_text("dict")
    lines_out = []
    for block in data.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            parts = []
            for span in line.get("spans", []):
                text = span.get("text") or ""
                flags = span.get("flags") or 0
                size = span.get("size") or 0
                marker = text.strip()
                is_super = bool(flags & 1) or (0 < size <= 5.0)
                if is_super and re.fullmatch(r"\d{1,2}\)?", marker):
                    continue
                parts.append(text)
            lines_out.append("".join(parts))
    return strip_footnote_markers("\n".join(lines_out))


def _page_numbers(text):
    values = []
    for matched in PAGE_NUMBER_RE.findall(text or ""):
        number = int(matched)
        if 1 <= number <= 999:
            values.append(number)
    return values


def looks_toc_page(text):
    compact = text or ""
    head = compact[:500]
    if not TOC_HEAD_RE.search(head):
        return False
    # 製品表の見出しや注文番号があるページは、目次語が混ざっても落とさない。
    if GAUGE_TABLE_RE.search(compact) and ORDER_CODE_RE.search(compact):
        return False
    if TABLE_HINT_RE.search(compact) and SHANK_RE.search(compact) and len(NUMBER_RE.findall(compact)) >= 12:
        model_like = len(re.findall(r"\b(?:BT|HSK|SK|CAT|PSC|BBT)\s*-?\s*\d{2}\s*-?\s*[A-Z0-9]", compact, re.IGNORECASE))
        if model_like >= 3:
            return False
    numbers = _page_numbers(compact)
    dotted = compact.count("・") + compact.count("...") + compact.count("…")
    sequential = 0
    for left, right in zip(numbers, numbers[1:]):
        if 0 < right - left <= 3:
            sequential += 1
    return len(numbers) >= 6 and (sequential >= 3 or dotted >= 8)


def looks_legend_page(text):
    compact = text or ""
    head = compact[:700]
    if not LEGEND_HEAD_RE.search(head):
        return False
    if GAUGE_TABLE_RE.search(compact) and ORDER_CODE_RE.search(compact):
        return False
    model_like = len(re.findall(r"\b(?:BT|HSK|SK|CAT|PSC|BBT)\s*-?\s*\d{2}\s*-?\s*[A-Z0-9.\-]+", compact, re.IGNORECASE))
    gauge_like = len(re.findall(r"\b(?:4[0-9]|[5-9]\d|1\d{2}|2\d{2})\b", compact))
    return model_like < 3 or gauge_like < 4


def classify_page(text, tables, scanned=False, extra_hints=None):
    compact = text or ""
    squeezed = squeeze_spaced_alnum(compact)
    search_text = compact + "\n" + squeezed
    stripped = compact.strip()
    shank_hits = len(SHANK_RE.findall(search_text))
    number_count = len(NUMBER_RE.findall(compact))
    density = _numeric_density(compact)
    table_rows = sum(len(table) for table in tables)
    looks_table = table_rows >= 3 or (number_count >= 12 and density >= 1.2)
    looks_holder_table = bool(
        TABLE_HINT_RE.search(search_text) or GAUGE_WORD_RE.search(search_text) or table_rows >= 3
    )
    for hint in extra_hints or []:
        hint_re = r"(?<![A-Za-z0-9])" + re.escape(str(hint)) + r"(?![A-Za-z0-9])"
        if hint and (re.search(hint_re, compact, re.IGNORECASE) or re.search(hint_re, squeezed, re.IGNORECASE)):
            looks_holder_table = True
            break
    order_hits = len(ORDER_CODE_RE.findall(search_text))
    if order_hits >= 1 and shank_hits >= 1:
        looks_holder_table = True
        if number_count >= 8:
            looks_table = True
    candidate = shank_hits >= 1 and looks_table and looks_holder_table
    if compact.count("・") >= 30 and not looks_holder_table:
        candidate = False
    head = compact[:700]
    if OVERVIEW_RE.search(head) and order_hits == 0:
        return False, False, "一覧ページ"
    if ACCESSORY_PAGE_RE.search(compact[:420]):
        return False, False, "付属品・延長ページ"
    head_text = compact[:1600] + "\n" + squeezed[:1600]
    collapsed_head = re.sub(r"\s+", "", compact[:2200]).upper()
    if (
        NON_HOLDER_PAGE_RE.search(head_text)
        or "HAIMERMILL" in collapsed_head
        or "F4002NN" in collapsed_head
        or "F4003NN" in collapsed_head
    ):
        return False, False, "ホルダー本体ではない"
    if looks_toc_page(compact):
        return False, False, "目次・索引ページ"
    if looks_legend_page(compact):
        return False, False, "型番凡例ページ"
    screw_head = compact[:900]
    if re.search(r"(アクセサリ|Accessories)", screw_head, re.IGNORECASE) and re.search(
        r"(クランピングスクリュー|CLAMPING\s*SCREWS)", screw_head, re.IGNORECASE
    ):
        return False, False, "付属品・延長ページ"
    needs_vlm = False
    reason = ""
    head = compact[:500]
    if SKIP_WORD_RE.search(head) and table_rows < 4:
        return False, False, "寸法表ではない"
    if SKIP_WORD_RE.search(compact) and shank_hits == 0:
        return False, False, "寸法表ではない"
    if len(stripped) < 40:
        if scanned:
            needs_vlm = True
            candidate = True
            reason = "テキストが少ない"
        else:
            return False, False, "寸法表ではない"
    elif candidate and table_rows == 0 and density < 0.8:
        needs_vlm = True
        reason = "表が崩れている"
    elif not candidate:
        reason = "寸法表ではない"
    return candidate, needs_vlm, reason


def _table_to_text(tables):
    lines = []
    for table in tables:
        for row in table:
            cells = ["" if cell is None else str(cell).replace("\n", " ").strip() for cell in row]
            if any(cells):
                lines.append(" | ".join(cells))
    return "\n".join(lines)


def render_page_png(doc, page_index, zoom=1.6):
    page = doc.load_page(page_index)
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
    return pix.tobytes("png")


def iter_pdf_pages(pdf_path, render_vlm=False, max_pages=None, max_candidates=None, extra_hints=None, fast_scan=False, only_pages=None):
    pdf_path = Path(pdf_path)
    doc = fitz.open(pdf_path)
    plumber = None
    if not fast_scan:
        try:
            plumber = pdfplumber.open(pdf_path)
        except Exception:
            plumber = None
    found = 0
    scanned = pdf_looks_scanned(doc)
    wanted = set(only_pages or [])
    try:
        limit = doc.page_count if max_pages is None else min(doc.page_count, max_pages)
        for index in range(limit):
            page_number = index + 1
            if wanted and page_number not in wanted:
                continue
            text = extract_page_text(doc.load_page(index))
            if not text.strip():
                text = strip_footnote_markers(doc.load_page(index).get_text("text") or "")
            tables = []
            candidate, needs_vlm, reason = classify_page(text, tables, scanned=scanned, extra_hints=extra_hints)
            # シャンクか注文番号があるページは、候補落ちでも表を見てから判定し直す。
            probe_tables = candidate or bool(SHANK_RE.search(text + "\n" + squeeze_spaced_alnum(text))) or bool(ORDER_CODE_RE.search(text))
            if probe_tables and plumber is not None and not fast_scan:
                plumber_page = None
                try:
                    plumber_page = plumber.pages[index]
                    raw_tables = plumber_page.extract_tables() or []
                    tables = [table for table in raw_tables if table]
                except Exception:
                    tables = []
                finally:
                    if plumber_page is not None:
                        plumber_page.close()
                candidate, needs_vlm, reason = classify_page(text, tables, scanned=scanned, extra_hints=extra_hints)
            if index % 40 == 39:
                gc.collect()
            image_png = None
            if render_vlm and needs_vlm and candidate:
                image_png = render_page_png(doc, index)
            table_text = _table_to_text(tables)
            combined = text
            if table_text:
                combined = text + "\n\n[tables]\n" + table_text
            page = PageExtract(
                pdf_path=str(pdf_path),
                page_index=index,
                text=combined,
                tables=tables,
                candidate=candidate,
                needs_vlm=needs_vlm,
                skip_reason=reason,
                image_png=image_png,
            )
            yield page
            if candidate:
                found += 1
                if max_candidates is not None and found >= max_candidates:
                    break
    finally:
        if plumber is not None:
            plumber.close()
        doc.close()


def extract_pdf(pdf_path, render_vlm=False, max_pages=None, max_candidates=None, extra_hints=None, fast_scan=False):
    return list(iter_pdf_pages(
        pdf_path,
        render_vlm=render_vlm,
        max_pages=max_pages,
        max_candidates=max_candidates,
        extra_hints=extra_hints,
        fast_scan=fast_scan,
    ))


def summarize_pdf(pdf_path, extra_hints=None):
    pages = 0
    candidates = 0
    vlm_pages = 0
    for page in iter_pdf_pages(pdf_path, render_vlm=False, extra_hints=extra_hints, fast_scan=True):
        pages += 1
        if page.candidate:
            candidates += 1
            if page.needs_vlm:
                vlm_pages += 1
    return {
        "pdf": Path(pdf_path).name,
        "pages": pages,
        "candidates": candidates,
        "vlm": vlm_pages,
        "text_candidates": candidates - vlm_pages,
    }
