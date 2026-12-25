# ゲージライン DB 作成を、コマンド入力なしで実行する GUI。

from __future__ import annotations

import ctypes
import json
import locale
import os
import queue
import shutil
import subprocess
import sys
import threading
import tkinter as tk
import urllib.error
import urllib.request
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

ROOT = Path(__file__).resolve().parent
SCRIPT = ROOT / "build_gauge_db.py"
PROFILE_PATH = ROOT / "config" / "vendor_profiles.yaml"
ICON_PATH = ROOT / "assets" / "gauge_db_builder_icon.ico"
ICON_PNG_PATH = ROOT / "assets" / "gauge_db_builder_icon.png"
APP_USER_MODEL_ID = "ManufacturingFoundations.HolderGaugeDbBuilder"
OUTPUT_DIR = ROOT / "output"
LOCALES_DIR = ROOT / "locales"
FALLBACK_LANGUAGE = "en"

DEFAULT_INPUT = ""
DEFAULT_STEP_DIR = ""
DEFAULT_OUTPUT = ""
DEFAULT_BASE_URL = "http://localhost:11434/v1"
DEFAULT_TEXT_MODEL = "qwen2.5:14b"
DEFAULT_VLM_MODEL = "qwen2.5vl:7b"

MODE_CATALOG = "catalog"
MODE_FILENAMES = "filenames"
MODE_MERGE = "merge"


def set_windows_app_id(app_id=APP_USER_MODEL_ID):
    if sys.platform != "win32":
        return False
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(str(app_id))
        return True
    except Exception:
        return False


def python_executable():
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        candidate = exe.with_name("python.exe")
        if candidate.is_file():
            return str(candidate)
    return str(exe)


def available_languages(locales_dir=None):
    folder = Path(locales_dir or LOCALES_DIR)
    if not folder.is_dir():
        return []
    return sorted(path.stem for path in folder.glob("*.json") if path.is_file())


def detect_language(locales_dir=None):
    available = available_languages(locales_dir)
    candidates = []
    if sys.platform == "win32":
        try:
            lang_id = int(ctypes.windll.kernel32.GetUserDefaultUILanguage())
            if (lang_id & 0x3FF) == 0x11:
                candidates.append("ja")
        except Exception:
            pass
    for value in (
        os.environ.get("GAUGE_DB_GUI_LANG"),
        os.environ.get("LANG"),
        os.environ.get("LC_ALL"),
        os.environ.get("LC_MESSAGES"),
    ):
        if value:
            candidates.append(str(value))
    try:
        current = locale.getlocale()[0]
        if current:
            candidates.append(current)
    except Exception:
        pass
    for item in candidates:
        lowered = str(item).strip().lower().replace("-", "_")
        code = lowered.split("_")[0].split(".")[0]
        if code == "ja" or "japan" in lowered:
            if "ja" in available:
                return "ja"
        if code in available:
            return code
    if FALLBACK_LANGUAGE in available:
        return FALLBACK_LANGUAGE
    if "ja" in available:
        return "ja"
    return available[0] if available else FALLBACK_LANGUAGE


def load_locale(language, locales_dir=None):
    folder = Path(locales_dir or LOCALES_DIR)
    path = folder / "{}.json".format(language)
    if not path.is_file():
        path = folder / "{}.json".format(FALLBACK_LANGUAGE)
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def load_vendor_names(path=None):
    path = Path(path or PROFILE_PATH)
    if not path.is_file():
        return []
    names = []
    in_vendors = False
    for raw in path.read_text(encoding="utf-8").splitlines():
        if raw.startswith("vendors:"):
            in_vendors = True
            continue
        if not in_vendors:
            continue
        if raw and not raw.startswith((" ", "\t")):
            break
        if raw.startswith("  ") and not raw.startswith("    ") and raw.strip().endswith(":"):
            names.append(raw.strip()[:-1])
    return names


def ensure_icon(source=None, dest=None):
    dest = Path(dest or ICON_PATH)
    source = Path(source) if source else dest
    try:
        if source.is_file() and source.resolve() != dest.resolve():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, dest)
        if dest.is_file():
            return dest
    except OSError:
        return dest if dest.is_file() else None
    return dest if dest.is_file() else None


def apply_window_icon(root, icon_path=None, png_path=None):
    path = Path(icon_path) if icon_path else ensure_icon()
    png = Path(png_path) if png_path else ICON_PNG_PATH
    applied = False
    if path is not None and path.is_file():
        try:
            root.iconbitmap(str(path))
            applied = True
        except tk.TclError:
            pass
    photo = None
    for candidate in (png, path):
        if candidate is None or not Path(candidate).is_file():
            continue
        try:
            photo = tk.PhotoImage(file=str(candidate))
            break
        except Exception:
            photo = None
    if photo is not None:
        try:
            root.iconphoto(True, photo)
            root._icon_photo = photo
            applied = True
        except tk.TclError:
            pass
    return applied


def _text(value):
    return str(value or "").strip()


def resolve_output_dir(value=""):
    text = _text(value)
    if not text:
        return OUTPUT_DIR
    path = Path(text)
    if not path.is_absolute():
        path = ROOT / path
    return path


def build_command(
    mode,
    input_dir="",
    vendor="",
    pdf="",
    pages="",
    max_pages="",
    dry_run=False,
    force=False,
    refresh=False,
    step_dir="",
    base_url="",
    text_model="",
    vlm_model="",
    output_dir="",
    python=None,
    script=None,
):
    command = [
        python or python_executable(),
        "-u",
        str(script or SCRIPT),
    ]
    vendor = _text(vendor)
    output_dir = _text(output_dir)
    if mode == MODE_MERGE:
        command.append("--merge-only")
        if output_dir:
            command.extend(["--output", output_dir])
        return command
    if mode == MODE_FILENAMES:
        command.append("--from-filenames")
        step_dir = _text(step_dir)
        if step_dir:
            command.extend(["--step-dir", step_dir])
        if vendor:
            command.extend(["--vendor", vendor])
        if force:
            command.append("--force")
        if output_dir:
            command.extend(["--output", output_dir])
        return command

    input_dir = _text(input_dir)
    if input_dir:
        command.extend(["--input", input_dir])
    if vendor:
        command.extend(["--vendor", vendor])
    pdf = _text(pdf)
    if pdf:
        command.extend(["--pdf", pdf])
    pages = _text(pages)
    if pages:
        command.extend(["--pages", pages])
    max_pages = _text(max_pages)
    if max_pages:
        command.extend(["--max-pages", max_pages])
    if dry_run:
        command.append("--dry-run")
    if force:
        command.append("--force")
    if refresh:
        command.append("--refresh")
    command.extend(["--base-url", _text(base_url) or DEFAULT_BASE_URL])
    command.extend(["--text-model", _text(text_model) or DEFAULT_TEXT_MODEL])
    command.extend(["--vlm-model", _text(vlm_model) or DEFAULT_VLM_MODEL])
    if output_dir:
        command.extend(["--output", output_dir])
    return command


def format_command(command):
    return subprocess.list2cmdline(command)


def check_ollama(base_url, timeout=3.0):
    base = _text(base_url) or DEFAULT_BASE_URL
    urls = [base.rstrip("/") + "/models"]
    if base.rstrip("/").endswith("/v1"):
        urls.append(base.rstrip("/")[:-3] + "/api/tags")
    last_error = ""
    for url in urls:
        try:
            with urllib.request.urlopen(url, timeout=timeout) as response:
                if 200 <= int(response.status) < 300:
                    return True, "ollama_ok", url
                last_error = "HTTP {}".format(response.status)
        except (urllib.error.URLError, TimeoutError, ValueError) as error:
            last_error = str(error)
    return False, "ollama_fail", last_error or base


def stop_process_tree(process):
    if process is None or process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    else:
        process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()


class GaugeDbGui:
    def __init__(self, root, language=None):
        self.root = root
        self.language = language or detect_language()
        self.strings = load_locale(self.language)
        self.root.title(self.t("window_title"))
        self.root.geometry("980x860")
        self.root.minsize(840, 740)
        self.process = None
        self.log_queue = queue.Queue()
        self.running = False
        self.input_widgets = []
        self.status_key = "status_idle"
        self.status_kwargs = {}
        self._i18n_widgets = []

        self.mode_var = tk.StringVar(value=MODE_CATALOG)
        self.input_var = tk.StringVar(value=DEFAULT_INPUT)
        self.output_var = tk.StringVar(value=DEFAULT_OUTPUT)
        self.vendor_var = tk.StringVar()
        self.pdf_var = tk.StringVar()
        self.pages_var = tk.StringVar()
        self.max_pages_var = tk.StringVar()
        self.dry_run_var = tk.BooleanVar(value=False)
        self.force_var = tk.BooleanVar(value=False)
        self.refresh_var = tk.BooleanVar(value=False)
        self.step_dir_var = tk.StringVar(value=DEFAULT_STEP_DIR)
        self.base_url_var = tk.StringVar(value=DEFAULT_BASE_URL)
        self.text_model_var = tk.StringVar(value=DEFAULT_TEXT_MODEL)
        self.vlm_model_var = tk.StringVar(value=DEFAULT_VLM_MODEL)
        self.status_var = tk.StringVar(value=self.t("status_idle"))
        self.preview_var = tk.StringVar()

        self._build()
        self._refresh_mode()
        self._refresh_preview()
        self.root.after(100, self._drain_log)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        for variable in (
            self.mode_var,
            self.input_var,
            self.output_var,
            self.vendor_var,
            self.pdf_var,
            self.pages_var,
            self.max_pages_var,
            self.dry_run_var,
            self.force_var,
            self.refresh_var,
            self.step_dir_var,
            self.base_url_var,
            self.text_model_var,
            self.vlm_model_var,
        ):
            variable.trace_add("write", lambda *_args: self._refresh_preview())

    def t(self, key, **kwargs):
        text = self.strings.get(key) or load_locale(FALLBACK_LANGUAGE).get(key) or key
        if kwargs:
            if key == "ollama_ok":
                kwargs = {"url": kwargs.get("url", kwargs.get("detail", ""))}
            elif key == "ollama_fail":
                kwargs = {"error": kwargs.get("error", kwargs.get("detail", ""))}
            try:
                return str(text).format(**kwargs)
            except (KeyError, IndexError, ValueError):
                return str(text)
        return str(text)

    def _bind_text(self, widget, key, option="text"):
        widget.configure(**{option: self.t(key)})
        self._i18n_widgets.append((widget, key, option))
        return widget

    def _refresh_language_choices(self):
        codes = available_languages() or [self.language]
        labels = []
        self._language_codes = []
        for code in codes:
            labels.append(load_locale(code).get("language_name") or code)
            self._language_codes.append(code)
        self.language_box.configure(values=labels)
        if self.language in self._language_codes:
            self.language_box.current(self._language_codes.index(self.language))
        elif labels:
            self.language_box.current(0)

    def _on_language_selected(self, _event=None):
        index = self.language_box.current()
        if index < 0 or index >= len(self._language_codes):
            return
        self.set_language(self._language_codes[index])

    def set_language(self, language):
        if language not in available_languages() and language != self.language:
            language = detect_language()
        self.language = language
        self.strings = load_locale(language)
        self.root.title(self.t("window_title"))
        for widget, key, option in self._i18n_widgets:
            try:
                widget.configure(**{option: self.t(key)})
            except tk.TclError:
                pass
        self.status_var.set(self.t(self.status_key, **self.status_kwargs))
        self._refresh_language_choices()
        if not self.running:
            self._refresh_mode()

    def _set_status(self, key, **kwargs):
        self.status_key = key
        self.status_kwargs = kwargs
        self.status_var.set(self.t(key, **kwargs))

    def _build(self):
        top = ttk.Frame(self.root)
        top.pack(fill="x", padx=8, pady=(8, 0))
        self._bind_text(ttk.Label(top), "language_label").pack(side="left")
        self.language_var = tk.StringVar()
        self.language_box = ttk.Combobox(top, textvariable=self.language_var, state="readonly", width=16)
        self.language_box.pack(side="left", padx=8)
        self.language_box.bind("<<ComboboxSelected>>", self._on_language_selected)
        self._refresh_language_choices()

        frame = ttk.Frame(self.root)
        frame.pack(fill="both", expand=True, padx=8, pady=8)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(9, weight=1)

        mode = ttk.LabelFrame(frame, text=self.t("mode_frame"))
        self._bind_text(mode, "mode_frame")
        mode.grid(row=0, column=0, columnspan=3, sticky="ew", padx=4, pady=4)
        self._bind_text(
            ttk.Radiobutton(mode, variable=self.mode_var, value=MODE_CATALOG, command=self._refresh_mode),
            "mode_catalog",
        ).pack(side="left", padx=8, pady=4)
        self._bind_text(
            ttk.Radiobutton(mode, variable=self.mode_var, value=MODE_FILENAMES, command=self._refresh_mode),
            "mode_filenames",
        ).pack(side="left", padx=8, pady=4)
        self._bind_text(
            ttk.Radiobutton(mode, variable=self.mode_var, value=MODE_MERGE, command=self._refresh_mode),
            "mode_merge",
        ).pack(side="left", padx=8, pady=4)
        self.mode_buttons = mode.winfo_children()

        common = ttk.LabelFrame(frame, text=self.t("common_frame"))
        self._bind_text(common, "common_frame")
        common.grid(row=1, column=0, columnspan=3, sticky="ew", padx=4, pady=4)
        common.columnconfigure(1, weight=1)
        self._path_row(common, 0, "output_folder", self.output_var, self._browse_output)
        self._bind_text(ttk.Label(common), "output_hint").grid(row=0, column=3, sticky="w", padx=8)
        self.common_frame = common

        self.catalog_frame = ttk.LabelFrame(frame, text=self.t("catalog_frame"))
        self._bind_text(self.catalog_frame, "catalog_frame")
        self.catalog_frame.grid(row=2, column=0, columnspan=3, sticky="ew", padx=4, pady=4)
        self.catalog_frame.columnconfigure(1, weight=1)
        self._path_row(self.catalog_frame, 0, "input_folder", self.input_var, self._browse_input)
        self._bind_text(ttk.Label(self.catalog_frame), "input_hint").grid(row=1, column=0, columnspan=3, sticky="w", padx=8)
        self._bind_text(ttk.Label(self.catalog_frame), "vendor").grid(row=2, column=0, sticky="w", padx=8, pady=4)
        vendors = [""] + load_vendor_names()
        self.vendor_box = ttk.Combobox(self.catalog_frame, textvariable=self.vendor_var, values=vendors)
        self.vendor_box.grid(row=2, column=1, sticky="ew", padx=4, pady=4)
        self._bind_text(ttk.Label(self.catalog_frame), "vendor_all").grid(row=2, column=2, sticky="w", padx=8)
        self._path_row(self.catalog_frame, 3, "pdf_optional", self.pdf_var, self._browse_pdf)
        self._entry_row(self.catalog_frame, 4, "pages", self.pages_var)
        self._entry_row(self.catalog_frame, 5, "max_pages", self.max_pages_var)
        flags = ttk.Frame(self.catalog_frame)
        flags.grid(row=6, column=0, columnspan=3, sticky="w", padx=8, pady=4)
        self.dry_run_check = self._bind_text(ttk.Checkbutton(flags, variable=self.dry_run_var), "dry_run")
        self.force_check = self._bind_text(ttk.Checkbutton(flags, variable=self.force_var), "force_cache")
        self.refresh_check = self._bind_text(ttk.Checkbutton(flags, variable=self.refresh_var), "refresh")
        self.dry_run_check.pack(side="left", padx=4)
        self.force_check.pack(side="left", padx=4)
        self.refresh_check.pack(side="left", padx=4)

        self.filename_frame = ttk.LabelFrame(frame, text=self.t("filename_frame"))
        self._bind_text(self.filename_frame, "filename_frame")
        self.filename_frame.grid(row=3, column=0, columnspan=3, sticky="ew", padx=4, pady=4)
        self.filename_frame.columnconfigure(1, weight=1)
        self._path_row(self.filename_frame, 0, "step_folder", self.step_dir_var, self._browse_step_dir)
        self._bind_text(ttk.Label(self.filename_frame), "vendor").grid(row=1, column=0, sticky="w", padx=8, pady=4)
        self.filename_vendor_box = ttk.Combobox(self.filename_frame, textvariable=self.vendor_var, values=vendors)
        self.filename_vendor_box.grid(row=1, column=1, sticky="ew", padx=4, pady=4)
        self.filename_force = self._bind_text(ttk.Checkbutton(self.filename_frame, variable=self.force_var), "filename_force")
        self.filename_force.grid(row=2, column=1, sticky="w", padx=4, pady=4)

        llm = ttk.LabelFrame(frame, text=self.t("llm_frame"))
        self._bind_text(llm, "llm_frame")
        llm.grid(row=4, column=0, columnspan=3, sticky="ew", padx=4, pady=4)
        llm.columnconfigure(1, weight=1)
        llm.columnconfigure(3, weight=1)
        self._labeled_entry(llm, 0, 0, "url", self.base_url_var)
        self._labeled_entry(llm, 0, 2, "text_model", self.text_model_var)
        self._labeled_entry(llm, 1, 0, "vlm_model", self.vlm_model_var)
        self.ollama_button = self._bind_text(ttk.Button(llm, command=self._check_ollama), "ollama_check")
        self.ollama_button.grid(row=1, column=2, columnspan=2, sticky="w", padx=8, pady=4)

        preview = ttk.LabelFrame(frame, text=self.t("command_preview"))
        self._bind_text(preview, "command_preview")
        preview.grid(row=5, column=0, columnspan=3, sticky="ew", padx=4, pady=4)
        preview.columnconfigure(0, weight=1)
        self.preview_entry = ttk.Entry(preview, textvariable=self.preview_var, state="readonly")
        self.preview_entry.grid(row=0, column=0, sticky="ew", padx=6, pady=6)

        buttons = ttk.Frame(frame)
        buttons.grid(row=6, column=0, columnspan=3, sticky="ew", padx=4, pady=4)
        self.run_button = self._bind_text(ttk.Button(buttons, command=self._start), "run")
        self.stop_button = self._bind_text(ttk.Button(buttons, command=self._stop_process, state="disabled"), "stop")
        self.open_button = self._bind_text(ttk.Button(buttons, command=self._open_output), "open_output")
        self.run_button.pack(side="left", padx=4)
        self.stop_button.pack(side="left", padx=4)
        self.open_button.pack(side="left", padx=4)
        ttk.Label(buttons, textvariable=self.status_var).pack(side="left", padx=12)

        log_box = ttk.Frame(frame)
        log_box.grid(row=9, column=0, columnspan=3, sticky="nsew", padx=4, pady=4)
        log_box.columnconfigure(0, weight=1)
        log_box.rowconfigure(0, weight=1)
        self.log = tk.Text(log_box, height=16, wrap="word")
        scroll = ttk.Scrollbar(log_box, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set, state="disabled")
        self.log.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")

        self.input_widgets = [
            self.vendor_box,
            self.filename_vendor_box,
            self.dry_run_check,
            self.force_check,
            self.refresh_check,
            self.filename_force,
            self.ollama_button,
            self.run_button,
        ]
        self.input_widgets.extend(self.mode_buttons)
        self.catalog_widgets = self._collect_inputs(self.catalog_frame)
        self.filename_widgets = self._collect_inputs(self.filename_frame)
        self.llm_widgets = self._collect_inputs(llm)
        self.common_widgets = self._collect_inputs(self.common_frame)

    def _collect_inputs(self, frame):
        widgets = []
        for child in frame.winfo_children():
            if isinstance(child, (ttk.Entry, ttk.Combobox, ttk.Button, ttk.Checkbutton)):
                widgets.append(child)
            elif isinstance(child, ttk.Frame):
                widgets.extend(self._collect_inputs(child))
        return widgets

    def _path_row(self, frame, row, key, variable, command):
        self._bind_text(ttk.Label(frame), key).grid(row=row, column=0, sticky="w", padx=8, pady=4)
        entry = ttk.Entry(frame, textvariable=variable)
        entry.grid(row=row, column=1, sticky="ew", padx=4, pady=4)
        button = self._bind_text(ttk.Button(frame, command=command), "browse")
        button.grid(row=row, column=2, padx=8, pady=4)

    def _entry_row(self, frame, row, key, variable):
        self._bind_text(ttk.Label(frame), key).grid(row=row, column=0, sticky="w", padx=8, pady=4)
        ttk.Entry(frame, textvariable=variable).grid(row=row, column=1, sticky="ew", padx=4, pady=4)

    def _labeled_entry(self, frame, row, column, key, variable):
        self._bind_text(ttk.Label(frame), key).grid(row=row, column=column, sticky="w", padx=8, pady=4)
        ttk.Entry(frame, textvariable=variable).grid(row=row, column=column + 1, sticky="ew", padx=4, pady=4)

    def _browse_input(self):
        initial = self.input_var.get().strip()
        chosen = filedialog.askdirectory(title=self.t("dialog_catalog"), initialdir=initial or str(ROOT))
        if chosen:
            self.input_var.set(chosen)

    def _browse_pdf(self):
        initial = self.input_var.get().strip()
        chosen = filedialog.askopenfilename(
            title=self.t("dialog_pdf"),
            initialdir=initial or str(ROOT),
            filetypes=[("PDF", "*.pdf"), (self.t("filetype_all"), "*.*")],
        )
        if chosen:
            self.pdf_var.set(chosen)

    def _browse_step_dir(self):
        initial = self.step_dir_var.get().strip()
        chosen = filedialog.askdirectory(title=self.t("dialog_step"), initialdir=initial or str(ROOT))
        if chosen:
            self.step_dir_var.set(chosen)

    def _browse_output(self):
        initial = self.output_var.get().strip()
        chosen = filedialog.askdirectory(title=self.t("dialog_output"), initialdir=initial or str(OUTPUT_DIR if OUTPUT_DIR.is_dir() else ROOT))
        if chosen:
            self.output_var.set(chosen)

    def _current_command(self):
        pdf = self.pdf_var.get().strip()
        if pdf:
            pdf = Path(pdf).name
        return build_command(
            self.mode_var.get(),
            input_dir=self.input_var.get(),
            vendor=self.vendor_var.get(),
            pdf=pdf,
            pages=self.pages_var.get(),
            max_pages=self.max_pages_var.get(),
            dry_run=self.dry_run_var.get(),
            force=self.force_var.get(),
            refresh=self.refresh_var.get(),
            step_dir=self.step_dir_var.get(),
            base_url=self.base_url_var.get(),
            text_model=self.text_model_var.get(),
            vlm_model=self.vlm_model_var.get(),
            output_dir=self.output_var.get(),
        )

    def _refresh_preview(self):
        try:
            self.preview_var.set(format_command(self._current_command()))
        except tk.TclError:
            pass

    def _set_widget_state(self, widgets, enabled):
        state = "normal" if enabled else "disabled"
        for widget in widgets:
            try:
                widget.configure(state=state)
            except tk.TclError:
                pass

    def _refresh_mode(self):
        if self.running:
            return
        mode = self.mode_var.get()
        catalog_on = mode == MODE_CATALOG
        filename_on = mode == MODE_FILENAMES
        self._set_widget_state(self.catalog_widgets, catalog_on)
        self._set_widget_state(self.filename_widgets, filename_on)
        self._set_widget_state(self.llm_widgets, catalog_on)
        self.ollama_button.configure(state="normal" if catalog_on else "disabled")
        self._refresh_preview()

    def _append_log(self, line):
        self.log.configure(state="normal")
        self.log.insert("end", line.rstrip() + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _set_running(self, running):
        self.running = running
        self.stop_button.configure(state="normal" if running else "disabled")
        if running:
            self._set_widget_state(self.input_widgets, False)
            self._set_widget_state(self.catalog_widgets, False)
            self._set_widget_state(self.filename_widgets, False)
            self._set_widget_state(self.llm_widgets, False)
            self._set_widget_state(self.common_widgets, False)
            self.run_button.configure(state="disabled")
        else:
            self._set_widget_state(self.input_widgets, True)
            self._set_widget_state(self.mode_buttons, True)
            self._set_widget_state(self.common_widgets, True)
            self._refresh_mode()
            self.run_button.configure(state="normal")

    def _validate(self):
        mode = self.mode_var.get()
        output_text = self.output_var.get().strip()
        if output_text:
            output_path = resolve_output_dir(output_text)
            if output_path.exists() and not output_path.is_dir():
                messagebox.showerror(self.t("error_title"), self.t("error_output_not_dir"))
                return False
        if mode == MODE_CATALOG:
            folder = self.input_var.get().strip()
            if not folder:
                messagebox.showerror(self.t("error_title"), self.t("error_catalog_required"))
                return False
            if not Path(folder).is_dir():
                messagebox.showerror(self.t("error_title"), self.t("error_catalog_missing"))
                return False
            pages = self.pages_var.get().strip()
            if pages:
                for item in pages.split(","):
                    item = item.strip()
                    if item and not item.isdigit():
                        messagebox.showerror(self.t("error_title"), self.t("error_pages"))
                        return False
            max_pages = self.max_pages_var.get().strip()
            if max_pages and not max_pages.isdigit():
                messagebox.showerror(self.t("error_title"), self.t("error_max_pages"))
                return False
        elif mode == MODE_FILENAMES:
            folder = self.step_dir_var.get().strip()
            if not folder:
                messagebox.showerror(self.t("error_title"), self.t("error_step_required"))
                return False
            if not Path(folder).is_dir():
                messagebox.showerror(self.t("error_title"), self.t("error_step_missing"))
                return False
        return True

    def _start(self):
        if self.running or not self._validate():
            return
        command = self._current_command()
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self._append_log(format_command(command))
        self._set_status("status_running")
        self._set_running(True)
        thread = threading.Thread(target=self._run_process, args=(command,), daemon=True)
        thread.start()

    def _run_process(self, command):
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        kwargs = {
            "cwd": str(ROOT),
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "bufsize": 1,
            "env": env,
        }
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self.process = subprocess.Popen(command, **kwargs)
            assert self.process.stdout is not None
            for line in self.process.stdout:
                self.log_queue.put(("line", line))
            code = self.process.wait()
            self.log_queue.put(("done", code))
        except Exception as error:
            self.log_queue.put(("line", self.t("log_start_failed", error=error)))
            self.log_queue.put(("done", 1))

    def _drain_log(self):
        try:
            while True:
                kind, payload = self.log_queue.get_nowait()
                if kind == "line":
                    self._append_log(payload)
                else:
                    self._set_status("status_exit", code=payload)
                    self._append_log(self.t("status_exit", code=payload))
                    self._set_running(False)
                    self.process = None
        except queue.Empty:
            pass
        self.root.after(100, self._drain_log)

    def _stop_process(self):
        if self.process is not None:
            self._append_log(self.t("log_stopping"))
            stop_process_tree(self.process)

    def _check_ollama(self):
        ok, key, detail = check_ollama(self.base_url_var.get())
        if key == "ollama_ok":
            message = self.t(key, url=detail)
        else:
            message = self.t(key, error=detail)
        self.status_key = key
        self.status_kwargs = {"url": detail} if ok else {"error": detail}
        self.status_var.set(message)
        self._append_log(message)
        if not ok:
            messagebox.showwarning("Ollama", message)

    def _open_output(self):
        folder = resolve_output_dir(self.output_var.get())
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(str(folder))

    def _on_close(self):
        if self.running:
            if not messagebox.askyesno(self.t("confirm_title"), self.t("confirm_close")):
                return
            self._stop_process()
        self.root.destroy()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    set_windows_app_id()
    root = tk.Tk()
    apply_window_icon(root)
    GaugeDbGui(root)
    if "--self-test" in argv:
        root.update_idletasks()
        root.update()
        applied = apply_window_icon(root)
        print("icon {}".format("yes" if applied else "no"), flush=True)
        root.destroy()
        return 0
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
