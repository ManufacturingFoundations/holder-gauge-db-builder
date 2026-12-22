# カタログ本文から、型番とゲージ長を表の列どおりに拾う。

from __future__ import annotations

import re

from normalize import model_norm, parse_shank, prepare_shank_text

NUMBER_RE = re.compile(r"^\d+(?:[.,]\d+)?$")
EMPTY_RE = re.compile(r"^[—–−\-]+$")
HAIMER_BASE_RE = re.compile(
    r"((?:CC\d|\d{2}(?:P|\.\d[A-Z]\d{2})?|[A-Z]\d{2}(?:/\d{2})?)\.\d{3}|\d{2}\.\d[A-Z]\d{2})(?:\.\.\.|…)?",
    re.IGNORECASE,
)
HAIMER_SUFFIX_RE = re.compile(r"^\.[A-Z0-9]+(?:\.[A-Z0-9]+)*$", re.IGNORECASE)
EMUGE_ORDER_RE = re.compile(
    r"^(?:F\d{3,}[A-Z0-9.]*|TCWN[A-Z0-9.]+|\d{4}\.\d{5,6}|\.\d{5,6})$",
    re.IGNORECASE,
)
SHANK_LINE_RE = re.compile(
    r"^(?:HSK-?[A-Z]?\d{2,3}|SK\s*\d{2}(?:\s*A[DF])?|BT-?P?\s*\d{2}|PSC\s*\d{2}|A\d{2,3})$",
    re.IGNORECASE,
)
ACCESSORY_MODEL_RE = re.compile(
    r"(?:^|-)(?:79|83|84|85)\.\d{3}|(?:^|-)(?:6649|6665)\.|(?:^|-)F09\d+",
    re.IGNORECASE,
)
PSC_SIZE = {"3": "32", "4": "40", "5": "50", "6": "63", "8": "80", "10": "80"}


def _lines(page_text):
    text = (page_text or "").split("[tables]")[0]
    cleaned = []
    for line in text.splitlines():
        line = re.sub(r"[\x00-\x1f]", "", line).strip()
        if line:
            cleaned.append(line)
    return cleaned


def _number(token):
    if not NUMBER_RE.match(token or ""):
        return None
    return float(token.replace(",", "."))


def is_accessory_model(model):
    return bool(ACCESSORY_MODEL_RE.search(model or ""))


def is_dimension_model(model):
    return bool(re.fullmatch(r"PSC\s*\d{2}", (model or "").strip(), re.IGNORECASE))


def haimer_rows_from_page(page_text):
    lines = _lines(page_text)
    rows = []
    index = 0
    while index < len(lines):
        if not re.search(r"(Length\s*A|長さ\s*/\s*Length\s*A)", lines[index], re.IGNORECASE):
            index += 1
            continue
        gauges = []
        look = index + 1
        while look < len(lines):
            line = lines[look]
            if re.search(r"(Order\s*No|注文番号|Bestell)", line, re.IGNORECASE):
                break
            if HAIMER_BASE_RE.match(line) or HAIMER_SUFFIX_RE.match(line):
                break
            tokens = line.split()
            useful = [token for token in tokens if _number(token) is not None or EMPTY_RE.match(token)]
            if useful and len(useful) == len(tokens):
                gauges.extend(useful)
                look += 1
                continue
            if gauges and not useful:
                break
            look += 1
        base = ""
        suffixes = []
        order = look
        interleaved = []
        while order < len(lines):
            line = lines[order]
            if re.search(r"(Length\s*A|長さ\s*/\s*Length\s*A)", line, re.IGNORECASE):
                break
            if re.search(r"(Accessories|別売り|See page|ページ参照)", line, re.IGNORECASE) and base:
                break
            matched = HAIMER_BASE_RE.search(line.replace("…", "..."))
            if matched and not base and not HAIMER_SUFFIX_RE.match(line):
                base = matched.group(1)
                order += 1
                continue
            if HAIMER_SUFFIX_RE.match(line):
                suffixes.append(line)
                order += 1
                continue
            gauge = _number(line)
            if gauge is not None and order + 1 < len(lines) and HAIMER_SUFFIX_RE.match(lines[order + 1]):
                interleaved.append((lines[order + 1], gauge))
                order += 2
                continue
            if base and (suffixes or interleaved):
                break
            order += 1
            if order > look + 40:
                break
        paired = []
        if interleaved and not suffixes:
            paired = interleaved
        elif base and suffixes and gauges:
            nonempty = [value for value in gauges if not EMPTY_RE.match(value)]
            if len(suffixes) == len(gauges):
                paired = [
                    (suffix, _number(gauge))
                    for suffix, gauge in zip(suffixes, gauges)
                    if not EMPTY_RE.match(gauge)
                ]
            elif len(suffixes) == len(nonempty):
                paired = [(suffix, _number(gauge)) for suffix, gauge in zip(suffixes, nonempty)]
        for suffix, gauge in paired:
            if gauge is None or is_accessory_model(base + suffix):
                continue
            rows.append({
                "model_raw": base + suffix,
                "shank_raw": "",
                "gauge_length": gauge,
                "gauge_symbol_raw": "A",
                "unit_raw": "mm",
                "confidence": 1.0,
            })
        index = max(order, index + 1)
    return rows


def _header_labels(lines):
    labels = []
    started = False
    for line in lines:
        compact = re.sub(r"\s+", "", line).upper()
        label = ""
        if compact in {"L1", "L1ER"} or compact.startswith("L1ER") and "GB" not in compact:
            label = "L1"
        elif "L1" in compact and "ER-GB" in compact.replace("ERGB", "ER-GB"):
            label = "L1GB"
        elif compact in {"L2", "L3", "L4"}:
            label = compact
        elif compact in {"SK", "BT", "HSK", "PSC", "HSK-A"}:
            label = "SHANK"
        elif compact.startswith("ØD") or compact.startswith("OD") or compact.startswith("øD".upper()):
            label = "D"
        elif compact in {"G", "T", "C", "ZA", "E"}:
            label = compact
        if label:
            labels.append(label)
            started = True
        elif started and (SHANK_LINE_RE.match(line) or EMUGE_ORDER_RE.match(line) or _number(line) is not None):
            break
    return labels


def _row_tokens_before(lines, order_index):
    tokens = []
    look = order_index - 1
    while look >= 0:
        line = lines[look]
        if EMUGE_ORDER_RE.match(line) or line.startswith("."):
            break
        if re.search(r"(Accessories|別売り|Zubehör)", line, re.IGNORECASE):
            break
        tokens.append(line)
        look -= 1
        if len(tokens) > 16:
            break
    tokens.reverse()
    return tokens


def _l1_from_tokens(tokens, labels):
    numbers = []
    shank = ""
    for token in tokens:
        if SHANK_LINE_RE.match(token) or parse_shank(token)[0]:
            if parse_shank(token)[0]:
                shank = token
        value = _number(token)
        if value is not None:
            numbers.append(value)
    if "L1" in labels and numbers:
        # シャンク行の後ろに寸法が並ぶ EMUGE 表では、L1 の直前までの数値位置を使う。
        before = labels[: labels.index("L1")]
        numeric_before = sum(1 for label in before if label in {"D", "L3", "SHANK"})
        # シャンク表記そのものは数値列に数えない。
        if "SHANK" in before:
            numeric_before -= 1
        if 0 <= numeric_before < len(numbers):
            # 行頭にシャンクサイズが数値で混ざる場合があるので、L1 候補を後ろから確認する。
            pass
    if "L2" in labels and "L1" in labels and len(numbers) >= 2:
        # L1 の次が L2。ねじ G の直前が L2 とは限らないので、L1 と L2 が連続する位置を探す。
        l1_at = labels.index("L1")
        dims_before = [label for label in labels[:l1_at] if label == "D" or label.startswith("L")]
        if len(numbers) > len(dims_before):
            return numbers[len(dims_before)], shank
    if "L1" in labels and "L3" in labels and len(numbers) >= 2:
        return numbers[-1] if not shank else numbers[-1], shank
    return None, shank


def emuge_rows_from_page(page_text):
    lines = _lines(page_text)
    labels = _header_labels(lines)
    rows = []
    base = ""
    last_shank = ""
    for index, line in enumerate(lines):
        if re.fullmatch(r"\d{4}[A-Z]?", line):
            base = line
        shank_hit = parse_shank(prepare_shank_text(line))
        if shank_hit[0] and (SHANK_LINE_RE.match(line) or line.upper().startswith(("HSK", "SK", "BT", "PSC"))):
            last_shank = line
        order_match = re.match(r"((?:F\d{3,}[A-Z0-9.]*|TCWN[A-Z0-9.]+|\d{4}\.\d{5,6}))", line, re.IGNORECASE)
        if not order_match and not (line.startswith(".") and base):
            continue
        order = order_match.group(1) if order_match else line
        model = order
        if order.startswith(".") and base:
            model = base + order
        tokens = _row_tokens_before(lines, index)
        gauge, shank = _pick_emuge_gauge(tokens, labels, lines, index)
        shank = shank or last_shank
        if gauge is None:
            continue
        if is_accessory_model(model):
            continue
        rows.append({
            "model_raw": model,
            "shank_raw": shank,
            "gauge_length": gauge,
            "gauge_symbol_raw": "L1",
            "unit_raw": "mm",
            "confidence": 1.0,
        })
    return rows


def _pick_emuge_gauge(tokens, labels, lines, order_index):
    shank = ""
    shank_at = None
    for offset, token in enumerate(tokens):
        family, _size = parse_shank(prepare_shank_text(token))
        if family and _number(token) is None:
            shank = token
            shank_at = offset
    numbers = [_number(token) for token in tokens if _number(token) is not None]
    numbers = [value for value in numbers if value is not None]
    # ドリル表: 寸法のあとシャンク、そのあと注文番号。L1 はシャンク直前。
    if shank_at is not None and shank_at == len(tokens) - 1 and len(numbers) >= 2:
        return numbers[-1], shank
    page = "\n".join(lines)
    has_l2 = bool(re.search(r"\bL\s*2\b", page))
    has_gb = "ER-GB" in page or "ERGB" in page.replace(" ", "")
    straight_fmc = bool(re.search(r"\bSW\b", page)) and bool(re.search(r"\bWAF\b", page)) and bool(re.search(r"\bL\s*1\b", page))
    thread_at = None
    if shank_at is not None:
        for offset in range(len(tokens) - 1, shank_at, -1):
            if re.match(r"^M\d", tokens[offset]):
                thread_at = offset
                break
    value_tokens = tokens[shank_at + 1:thread_at] if shank_at is not None and thread_at is not None and thread_at > shank_at else (
        tokens[shank_at + 1:] if shank_at is not None else tokens
    )
    before = [_number(token) for token in value_tokens]
    before = [value for value in before if value is not None]
    if shank_at is not None and has_gb:
        # シャンク直後の径を2つ飛ばし、L1 ER を取る。空欄なら次の L1 ER-GB。
        seen_numbers = 0
        for token in value_tokens:
            if _number(token) is None and not EMPTY_RE.match(token):
                continue
            if seen_numbers < 2 and _number(token) is not None:
                seen_numbers += 1
                continue
            if EMPTY_RE.match(token):
                continue
            number = _number(token)
            if number is not None and number >= 20:
                return number, shank
    # タップ表は、シャンク直後の径より大きい最初の長さを L1 とする。L2 や L3 が L1 より長くても拾わない。
    if shank_at is not None and has_l2:
        start = shank_at + 1
        end = thread_at if thread_at is not None else len(tokens)
        last_range = None
        for offset in range(start, end):
            if re.match(r"^M\d", tokens[offset]):
                last_range = offset
        if last_range is not None:
            start = last_range + 1
        dims = [_number(token) for token in tokens[start:end]]
        dims = [value for value in dims if value is not None]
        if thread_at is None:
            dims = _without_trailing_compensation(dims)
        picked = _first_projection(dims)
        if picked is not None:
            return picked, shank
    # ストレートシャンクの FMC は、末尾の SW ではなく L1 列を使う。
    if straight_fmc and len(numbers) >= 3 and numbers[-3] >= 20:
        return numbers[-3], shank
    # ねじの後ろに L1 があるタップ表と、FPC / PGR は注文番号直前が L1。
    usable = _without_trailing_compensation(numbers)
    if usable and usable[-1] >= 20:
        return usable[-1], shank
    long_values = [value for value in usable if value >= 20]
    if long_values:
        return long_values[-1], shank
    return None, shank


def _first_projection(numbers):
    if len(numbers) < 2:
        return None
    peak = numbers[0]
    for value in numbers[1:]:
        if value >= 20 and value > peak + 10:
            return value
        if value > peak:
            peak = value
    return None


def _without_trailing_compensation(numbers):
    trimmed = list(numbers)
    if any(value >= 20 for value in trimmed):
        while trimmed and trimmed[-1] < 10:
            trimmed.pop()
    return trimmed


def shank_near_model(page_text, model):
    lines = _lines(page_text)
    target = model_norm(model)
    if not target:
        return "", ""
    current = ("", "")
    page_family, page_size = parse_shank(prepare_shank_text(page_text or ""))
    for line in lines:
        family, size = parse_shank(prepare_shank_text(line))
        if family and (SHANK_LINE_RE.match(line) or re.search(r"\b(?:BT|SK|HSK|PSC|CAPTO)\b", line, re.IGNORECASE)):
            current = (family, size)
        compact = model_norm(line)
        if target and (target in compact or compact.endswith(target) or target.endswith(compact) and len(compact) >= 6):
            if current[0]:
                return _unify_psc(current, page_text)
            break
    return _unify_psc(current if current[0] else (page_family, page_size), page_text)


def _unify_psc(pair, page_text):
    family, size = pair
    text = prepare_shank_text(page_text or "")
    if "PSC" in text.upper() or re.search(r"\bCC\d", text):
        if family == "CAPTO":
            return "PSC", PSC_SIZE.get(size, size)
        if family == "PSC":
            return family, size
    return family, size


def catalog_rows(page_text, vendor):
    vendor_key = (vendor or "").upper()
    if vendor_key == "HAIMER":
        return haimer_rows_from_page(page_text)
    if vendor_key == "EMUGE-FRANKEN":
        return emuge_rows_from_page(page_text)
    return []
