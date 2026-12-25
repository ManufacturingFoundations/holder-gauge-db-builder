[English](README.md) | [日本語](README.ja.md)

# Holder Gauge-Line Database

Build CSV files of model numbers, official gauge lengths, and holder types from tool-holder catalog PDFs.

## Setup

```bat
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Ollama must be running at `http://localhost:11434/v1`. The default models are `qwen2.5:14b` and `qwen2.5vl:7b`.

## Input folder

Place catalog PDFs in vendor subfolders under one parent folder.

```text
catalog/
  NIKKEN/
    nc_tool_system.pdf
  HAIMER/
    Master-catalog_JP.pdf
```

Pass that parent folder to `--input`. The GUI input folder uses the same layout.

## GUI

Run `launch_gui.bat` to extract catalog data, parse STEP file names, and merge CSV files without typing commands.

The GUI starts in Japanese when the OS UI language is Japanese, otherwise English. Use the language box at the top to switch between `日本語` and `English` immediately. Strings live in `locales/ja.json` and `locales/en.json`. Adding another file in the same format adds that language to the list.

- For catalog extraction, choose the parent folder that contains the vendor subfolders.
- Leave the output folder blank to use the project `output` folder. If you set a folder, CSV files are written there.
- If the input folder or STEP folder is empty, the GUI shows a message and stops.

CLI logs and help text stay in the language of the command-line tools. Changing the GUI language does not translate them.

## Usage

Count candidate pages only.

```bat
.\.venv\Scripts\python.exe build_gauge_db.py --input .\catalog --dry-run
```

`--max-pages` is the candidate-page limit per vendor. Extract a few pages from one vendor.

```bat
.\.venv\Scripts\python.exe build_gauge_db.py --input .\catalog --vendor NIKKEN --max-pages 5
.\.venv\Scripts\python.exe build_gauge_db.py --input .\catalog --vendor NIKKEN --pdf nc_tool_system --max-pages 5
.\.venv\Scripts\python.exe build_gauge_db.py --input .\catalog --vendor HAIMER --pdf Master-catalog_JP --pages 234,243,264 --refresh
```

Extract from STEP file names. `--step-dir` is the parent folder that contains the vendor subfolders.

```bat
.\.venv\Scripts\python.exe build_gauge_db.py --from-filenames --step-dir .\step_models --output .\output
```

Merge existing CSV files. If `--output` is omitted, the project `output` folder is used.

```bat
.\.venv\Scripts\python.exe build_gauge_db.py --merge-only
.\.venv\Scripts\python.exe build_gauge_db.py --merge-only --output .\output
```

Output files are `<output>/<vendor>_gauge_db.csv`, `<output>/<vendor>_needs_review.csv`, and `<output>/all_vendors_gauge_db.csv`. Encoding is UTF-8 BOM. Intermediate results stay in `cache/<vendor>/<pdf>/page_XXXX.json`, and a rerun skips pages that are already processed. Use `--force` or `--refresh` to redo work. `--pages` processes only the listed pages and writes `<output>/spot_<vendor>_<pdf>_gauge_db.csv`. `--dry-run` counts candidates with PyMuPDF only. If `--input` or `--step-dir` is empty, the tool prints a message and stops.

Add vendor-specific symbols and series names in `config/vendor_profiles.yaml`.
