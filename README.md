# ホルダーゲージライン DB

メーカーの工具ホルダーカタログ PDF から、型番、公式ゲージ長、ホルダー種別の CSV を作ります。

## 準備

```bat
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Ollama が `http://localhost:11434/v1` で動いている必要があります。既定モデルは `qwen2.5:14b` と `qwen2.5vl:7b` です。

## GUI

`launch_gui.bat` を実行すると、コマンド入力なしで抽出・ファイル名解析・CSV マージができます。

## 使い方

候補ページだけ確認する。

```bat
.\.venv\Scripts\python.exe build_gauge_db.py --dry-run
```

`--max-pages` はメーカーごとの候補ページ上限です。1 社だけ少数ページで抽出する。

```bat
.\.venv\Scripts\python.exe build_gauge_db.py --vendor NIKKEN --max-pages 5
.\.venv\Scripts\python.exe build_gauge_db.py --vendor NIKKEN --pdf nc_tool_system --max-pages 5
.\.venv\Scripts\python.exe build_gauge_db.py --vendor HAIMER --pdf Master-catalog_JP --pages 234,243,264 --refresh
```

既存 CSV を結合する。

```bat
.\.venv\Scripts\python.exe build_gauge_db.py --merge-only
```

出力は `output/<vendor>_gauge_db.csv`、`output/<vendor>_needs_review.csv`、`output/all_vendors_gauge_db.csv` です。文字コードは UTF-8 BOM です。途中結果は `cache/<vendor>/<pdf>/page_XXXX.json` に残し、再実行時は処理済みページを飛ばします。やり直すときは `--force` または `--refresh` を付けます。`--pages` は指定ページだけを処理し、結果は `output/spot_<vendor>_<pdf>_gauge_db.csv` に書きます。`--dry-run` は PyMuPDF だけで候補を数えます。

メーカー固有の記号やシリーズ名は `config/vendor_profiles.yaml` で足します。
