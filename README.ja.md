[English](README.md) | [日本語](README.ja.md)

# ホルダーゲージライン DB

メーカーの工具ホルダーカタログ PDF から、型番、公式ゲージ長、ホルダー種別の CSV を作ります。

## 準備

```bat
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Ollama が `http://localhost:11434/v1` で動いている必要があります。既定モデルは `qwen2.5:14b` と `qwen2.5vl:7b` です。

## 入力フォルダ

カタログ PDF は、親フォルダの直下にメーカー別サブフォルダを置き、その中へ PDF を入れます。

```text
catalog/
  NIKKEN/
    nc_tool_system.pdf
  HAIMER/
    Master-catalog_JP.pdf
```

`--input` にはこの親フォルダを指定します。GUI の入力フォルダも同じです。

## GUI

`launch_gui.bat` を実行すると、コマンド入力なしで抽出・ファイル名解析・CSV マージができます。

起動時は OS の表示言語が日本語なら日本語、それ以外は英語です。画面上部の言語欄で `日本語` / `English` を切り替えられます。文言は `locales/ja.json` と `locales/en.json` にあり、同じ形式の言語ファイルを足せば選択肢が増えます。

- カタログ抽出の入力フォルダには、直下にメーカー別サブフォルダを置く親フォルダを指定します。
- 出力フォルダは空欄ならプロジェクト直下の `output` です。指定した場合は、そのフォルダへ CSV を書きます。
- 入力フォルダまたは STEP フォルダが空のまま実行すると、案内を出して止まります。

CLI のログとヘルプは、画面の言語を切り替えても変わりません。

## 使い方

候補ページだけ確認する。

```bat
.\.venv\Scripts\python.exe build_gauge_db.py --input .\catalog --dry-run
```

`--max-pages` はメーカーごとの候補ページ上限です。1 社だけ少数ページで抽出する。

```bat
.\.venv\Scripts\python.exe build_gauge_db.py --input .\catalog --vendor NIKKEN --max-pages 5
.\.venv\Scripts\python.exe build_gauge_db.py --input .\catalog --vendor NIKKEN --pdf nc_tool_system --max-pages 5
.\.venv\Scripts\python.exe build_gauge_db.py --input .\catalog --vendor HAIMER --pdf Master-catalog_JP --pages 234,243,264 --refresh
```

STEP ファイル名から抽出する。`--step-dir` には、メーカー別サブフォルダを持つ親フォルダを指定します。

```bat
.\.venv\Scripts\python.exe build_gauge_db.py --from-filenames --step-dir .\step_models --output .\output
```

既存 CSV を結合する。`--output` を省略するとプロジェクト直下の `output` を使います。

```bat
.\.venv\Scripts\python.exe build_gauge_db.py --merge-only
.\.venv\Scripts\python.exe build_gauge_db.py --merge-only --output .\output
```

出力は `<output>/<vendor>_gauge_db.csv`、`<output>/<vendor>_needs_review.csv`、`<output>/all_vendors_gauge_db.csv` です。文字コードは UTF-8 BOM です。途中結果は `cache/<vendor>/<pdf>/page_XXXX.json` に残し、再実行時は処理済みページを飛ばします。やり直すときは `--force` または `--refresh` を付けます。`--pages` は指定ページだけを処理し、結果は `<output>/spot_<vendor>_<pdf>_gauge_db.csv` に書きます。`--dry-run` は PyMuPDF だけで候補を数えます。`--input` または `--step-dir` が空のときは案内を出して停止します。

メーカー固有の記号やシリーズ名は `config/vendor_profiles.yaml` で足します。
