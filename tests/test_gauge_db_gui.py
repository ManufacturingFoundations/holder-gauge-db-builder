# GUI のコマンド組み立てとメーカー一覧を確認する。

from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gauge_db_gui import (  # noqa: E402
    APP_USER_MODEL_ID,
    DEFAULT_BASE_URL,
    DEFAULT_TEXT_MODEL,
    DEFAULT_VLM_MODEL,
    ICON_PATH,
    ICON_PNG_PATH,
    MODE_CATALOG,
    OUTPUT_DIR,
    MODE_FILENAMES,
    MODE_MERGE,
    SCRIPT,
    apply_window_icon,
    build_command,
    format_command,
    load_vendor_names,
    resolve_output_dir,
    set_windows_app_id,
)


def test_catalog_command_includes_optional_flags():
    command = build_command(
        MODE_CATALOG,
        input_dir=r"D:\カタログ",
        vendor="NIKKEN",
        pdf="nc_tool_system.pdf",
        pages="234,243",
        max_pages="5",
        dry_run=True,
        force=True,
        refresh=True,
        python="python.exe",
        script=SCRIPT,
    )
    assert command[:3] == ["python.exe", "-u", str(SCRIPT)]
    assert command[command.index("--input") + 1] == r"D:\カタログ"
    assert command[command.index("--vendor") + 1] == "NIKKEN"
    assert command[command.index("--pdf") + 1] == "nc_tool_system.pdf"
    assert command[command.index("--pages") + 1] == "234,243"
    assert command[command.index("--max-pages") + 1] == "5"
    assert "--dry-run" in command
    assert "--force" in command
    assert "--refresh" in command
    assert command[command.index("--base-url") + 1] == DEFAULT_BASE_URL
    assert command[command.index("--text-model") + 1] == DEFAULT_TEXT_MODEL
    assert command[command.index("--vlm-model") + 1] == DEFAULT_VLM_MODEL
    assert "--from-filenames" not in command
    assert "--merge-only" not in command
    assert "--output" not in command


def test_catalog_command_blank_vendor_means_all():
    command = build_command(MODE_CATALOG, python="python.exe", script=SCRIPT)
    assert "--vendor" not in command
    assert "--input" not in command
    assert "--output" not in command
    assert "--dry-run" not in command


def test_filename_command_uses_step_dir_and_force():
    command = build_command(
        MODE_FILENAMES,
        vendor="BIG",
        force=True,
        step_dir=r"C:\holders\step",
        python="python.exe",
        script=SCRIPT,
    )
    assert "--from-filenames" in command
    assert command[command.index("--step-dir") + 1] == r"C:\holders\step"
    assert command[command.index("--vendor") + 1] == "BIG"
    assert "--force" in command
    assert "--input" not in command
    assert "--base-url" not in command
    assert "--output" not in command


def test_merge_only_command():
    command = build_command(MODE_MERGE, vendor="NIKKEN", python="python.exe", script=SCRIPT)
    assert command == ["python.exe", "-u", str(SCRIPT), "--merge-only"]


def test_output_folder_is_passed_for_all_modes():
    catalog = build_command(
        MODE_CATALOG,
        input_dir=r"C:\holders\catalog",
        output_dir=r"C:\holders\csv",
        python="python.exe",
        script=SCRIPT,
    )
    filenames = build_command(
        MODE_FILENAMES,
        step_dir=r"C:\holders\step",
        output_dir=r"C:\holders\csv",
        python="python.exe",
        script=SCRIPT,
    )
    merge = build_command(
        MODE_MERGE,
        output_dir=r"C:\holders\csv",
        python="python.exe",
        script=SCRIPT,
    )
    assert catalog[catalog.index("--output") + 1] == r"C:\holders\csv"
    assert filenames[filenames.index("--output") + 1] == r"C:\holders\csv"
    assert merge == ["python.exe", "-u", str(SCRIPT), "--merge-only", "--output", r"C:\holders\csv"]


def test_blank_output_resolves_to_project_output():
    assert resolve_output_dir("") == OUTPUT_DIR
    assert resolve_output_dir("   ") == OUTPUT_DIR
    assert resolve_output_dir(r"C:\holders\csv") == Path(r"C:\holders\csv")
    assert resolve_output_dir("csv_out") == ROOT / "csv_out"


def test_vendor_names_come_from_profiles():
    names = load_vendor_names()
    assert "BIG" in names
    assert "NTTOOL" in names
    assert "Sandvik Coromant" in names
    assert "SHOWA TOOL" in names
    assert "defaults" not in names


def test_format_command_quotes_spaces():
    text = format_command(["python.exe", "-u", "build_gauge_db.py", "--vendor", "Sandvik Coromant"])
    assert "Sandvik Coromant" in text


def test_app_id_is_set_before_tk():
    source = (ROOT / "gauge_db_gui.py").read_text(encoding="utf-8")
    assert "SetCurrentProcessExplicitAppUserModelID" in source
    assert APP_USER_MODEL_ID in source
    assert source.index("set_windows_app_id()") < source.index("root = tk.Tk()")


def test_window_icon_sets_bitmap_and_photo():
    assert ICON_PATH.is_file()
    if sys.platform == "win32":
        assert set_windows_app_id()
    root = tk.Tk()
    root.withdraw()
    try:
        assert apply_window_icon(root)
        assert getattr(root, "_icon_photo", None) is not None
        if ICON_PNG_PATH.is_file():
            assert root._icon_photo.width() > 0
    finally:
        root.destroy()


def test_iconphoto_falls_back_when_image_load_fails(monkeypatch):
    root = tk.Tk()
    root.withdraw()
    try:
        def boom(*_args, **_kwargs):
            raise tk.TclError("no image")

        monkeypatch.setattr(tk, "PhotoImage", boom)
        applied = apply_window_icon(root)
        assert applied
        assert getattr(root, "_icon_photo", None) is None
    finally:
        root.destroy()

