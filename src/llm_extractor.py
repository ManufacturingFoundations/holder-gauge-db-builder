# ページ単位でローカル LLM にカテゴリとゲージ長を抽出させ、結果をキャッシュする。

from __future__ import annotations

import base64
import json
import re
from pathlib import Path

from openai import OpenAI
from pydantic import BaseModel, Field, ValidationError

from normalize import CATEGORY_IDS

PAGE_META_SCHEMA = {
    "type": "object",
    "properties": {
        "category_raw": {"type": "string"},
        "category_id": {"type": "string", "enum": CATEGORY_IDS},
        "gauge_symbol": {"type": "string"},
        "gauge_symbol_reason": {"type": "string"},
        "model_prefix": {"type": "string"},
        "unit": {"type": "string", "enum": ["mm", "inch"]},
    },
    "required": ["category_raw", "category_id", "gauge_symbol", "gauge_symbol_reason", "model_prefix", "unit"],
}

ROW_SCHEMA = {
    "type": "object",
    "properties": {
        "rows": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "model_raw": {"type": "string"},
                    "shank_raw": {"type": "string"},
                    "gauge_length": {"type": ["number", "null"]},
                    "gauge_symbol_raw": {"type": "string"},
                    "unit_raw": {"type": "string"},
                    "confidence": {"type": "number"},
                },
                "required": ["model_raw", "shank_raw", "gauge_length", "gauge_symbol_raw", "unit_raw", "confidence"],
            },
        }
    },
    "required": ["rows"],
}


class PageMeta(BaseModel):
    category_raw: str = ""
    category_id: str = "other"
    gauge_symbol: str = ""
    gauge_symbol_reason: str = ""
    model_prefix: str = ""
    unit: str = "mm"


class GaugeRow(BaseModel):
    model_raw: str
    shank_raw: str = ""
    gauge_length: float | None = None
    gauge_symbol_raw: str = ""
    unit_raw: str = "mm"
    confidence: float = 0.0


class RowBatch(BaseModel):
    rows: list[GaugeRow] = Field(default_factory=list)


def cache_path(cache_root, vendor, pdf_stem, page_number):
    folder = Path(cache_root) / vendor / pdf_stem
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "page_{:04d}.json".format(page_number)


def load_cache(path):
    path = Path(path)
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def save_cache(path, payload):
    Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _client(base_url):
    return OpenAI(base_url=base_url, api_key="ollama", timeout=600.0)


def _parse_json(text):
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?", "", text).strip()
        text = re.sub(r"```$", "", text).strip()
    return json.loads(text)


def _chat(client, model, messages, schema, max_tokens):
    kwargs = {
        "model": model,
        "messages": messages,
        "temperature": 0,
        "max_tokens": max_tokens,
    }
    attempts = [
        dict(kwargs, extra_body={"options": {"num_ctx": 16384}}, response_format={
            "type": "json_schema",
            "json_schema": {"name": "extract", "schema": schema, "strict": False},
        }),
        dict(kwargs, extra_body={"options": {"num_ctx": 16384}}, response_format={"type": "json_object"}),
        dict(kwargs, extra_body={"options": {"num_ctx": 16384}}, response_format={"type": "json_object"}),
    ]
    last_error = None
    for attempt in attempts:
        try:
            response = client.chat.completions.create(**attempt)
            return _parse_json(response.choices[0].message.content)
        except Exception as exc:
            last_error = exc
    raise last_error


def _user_content(prompt, image_png):
    if not image_png:
        return prompt
    encoded = base64.b64encode(image_png).decode("ascii")
    return [
        {"type": "text", "text": prompt},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + encoded}},
    ]


def extract_page(page, vendor, profile, base_url, text_model, vlm_model):
    client = _client(base_url)
    model = vlm_model if page.needs_vlm else text_model
    hints = {
        "vendor": vendor,
        "gauge_symbols": profile.get("gauge_symbols") or [],
        "unit_default": profile.get("unit") or "mm",
        "series_category": profile.get("series_category") or {},
        "prompt_notes": profile.get("prompt_notes") or [],
    }
    notes = "\n".join("- {}".format(item) for item in (profile.get("prompt_notes") or []))
    text = page.text[:14000]
    meta_prompt = (
        "工具ホルダーのカタログページです。ゲージ長はゲージラインから工具またはカッター基準端面までの長さです。\n"
        "ページ見出しや単位表記が inch（[inch], in, \" 等）で、1.0〜15.0 程度の小数が並ぶ表は unit を inch にしてください。\n"
        "次の JSON だけを返してください。category_id は固定マスターのいずれかです。\n"
        "メーカー注意:\n{}\n"
        "ヒント: {}\n\n本文:\n{}".format(notes, json.dumps(hints, ensure_ascii=False), text)
    )
    meta_raw = _chat(
        client,
        model,
        [
            {"role": "system", "content": "あなたは工具カタログの寸法表を読む係です。JSON 以外は返しません。"},
            {"role": "user", "content": _user_content(meta_prompt, page.image_png if page.needs_vlm else None)},
        ],
        PAGE_META_SCHEMA,
        400,
    )
    try:
        meta = PageMeta.model_validate(meta_raw)
    except ValidationError:
        meta = PageMeta()
    if meta.category_id not in CATEGORY_IDS:
        meta.category_id = "other"

    row_prompt = (
        "同じページの寸法表から、ホルダー行だけを抽出してください。\n"
        "主軸テーパーシャンクを持つツールホルダー本体のみを抽出し、コレット単体・ナット・スパナ・プルスタッド・インターフェース単体などの付属品行は含めないこと。\n"
        "型番の ... 省略表記は展開し、展開できない場合は出力しないこと。\n"
        "マトリクス表ではベース番号とサフィックスを結合し、空欄の組み合わせは出さないこと。注文番号の末尾 .30 などは落とさないこと。\n"
        "型番と数値のゲージ長がある行だけを返してください。見出し、写真、目次、シリーズ名だけの行は含めません。\n"
        "目次・索引ページでは rows を空配列にしてください。ページ番号をゲージ長として読まないでください。\n"
        "型番の呼び方・命名規則・記号説明などの凡例ページでは rows を空配列にしてください。\n"
        "カッター本体、エンドミル、交換ヘッド、インサートなど、主軸シャンク（BT / HSK / SK / CAT / PSC / KM 等）を持たない刃物単体は抽出しないでください。\n"
        "寸法表が無ければ rows は空配列です。完成している型番には prefix を連結しないでください。ゲージ長は指定記号の列です。\n"
        "L1 と L3 が両方ある表では、L3 ではなく L1 を使ってください。\n"
        "HAIMER は Length A だけを使い、L 列や ØD2 は使わないでください。EMUGE は L1 だけを使い、øD2 や L2 は使わないでください。\n"
        "軸方向補正量、ストローク、公差、0.5 のような小寸法はゲージ長にしないでください。L1 は主軸基準面からの突き出しで、通常 20 mm 以上です。\n"
        "ページ見出しや単位表記が inch（[inch], in, \" 等）の表で、1.0〜15.0 程度の小数が並んでいる場合は、必ず unit_raw を inch と出力してください。\n"
        "エンドミル本体、バランシングアダプター、クランピングスクリュー、ドライバー、コレット単体は出力しないでください。\n"
        "ナット、締付けボルト、レンチ、PSC の寸法一覧行は出力しないでください。\n"
        "メーカー注意:\n{}\n"
        "ページ規則: {}\n\n本文:\n{}".format(notes, meta.model_dump_json(), text)
    )
    row_raw = _chat(
        client,
        model,
        [
            {"role": "system", "content": "寸法表の各行を JSON で返します。切削工具そのものの行は含めません。"},
            {"role": "user", "content": _user_content(row_prompt, page.image_png if page.needs_vlm else None)},
        ],
        ROW_SCHEMA,
        6144,
    )
    try:
        batch = RowBatch.model_validate(row_raw)
    except ValidationError:
        batch = RowBatch()
    rows = []
    for item in batch.rows:
        payload = item.model_dump()
        if payload.get("gauge_length") in (None, ""):
            continue
        payload["category_raw"] = meta.category_raw
        payload["category_id"] = meta.category_id
        payload["model_prefix"] = meta.model_prefix
        if not payload.get("gauge_symbol_raw"):
            payload["gauge_symbol_raw"] = meta.gauge_symbol
        if not payload.get("unit_raw"):
            payload["unit_raw"] = meta.unit
        rows.append(payload)
    return {"meta": meta.model_dump(), "rows": rows, "model": model}
