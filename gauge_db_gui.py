# ゲージライン DB 作成を、コマンド入力なしで実行する GUI。

from __future__ import annotations

import ctypes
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
                    return True, "接続できました: {}".format(url)
                last_error = "HTTP {}".format(response.status)
        except (urllib.error.URLError, TimeoutError, ValueError) as error:
            last_error = str(error)
    return False, "接続できません: {}".format(last_error or base)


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
    def __init__(self, root):
        self.root = root
        self.root.title("ホルダーゲージライン DB 作成")
        self.root.geometry("980x820")
        self.root.minsize(840, 700)
        self.process = None
        self.log_queue = queue.Queue()
        self.running = False
        self.input_widgets = []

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
        self.status_var = tk.StringVar(value="待機中")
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

    def _build(self):
        frame = ttk.Frame(self.root)
        frame.pack(fill="both", expand=True, padx=8, pady=8)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(9, weight=1)

        mode = ttk.LabelFrame(frame, text="実行モード")
        mode.grid(row=0, column=0, columnspan=3, sticky="ew", padx=4, pady=4)
        ttk.Radiobutton(mode, text="カタログ PDF 抽出", variable=self.mode_var, value=MODE_CATALOG, command=self._refresh_mode).pack(side="left", padx=8, pady=4)
        ttk.Radiobutton(mode, text="STEP ファイル名から抽出", variable=self.mode_var, value=MODE_FILENAMES, command=self._refresh_mode).pack(side="left", padx=8, pady=4)
        ttk.Radiobutton(mode, text="全メーカー CSV マージのみ", variable=self.mode_var, value=MODE_MERGE, command=self._refresh_mode).pack(side="left", padx=8, pady=4)
        self.mode_buttons = mode.winfo_children()

        common = ttk.LabelFrame(frame, text="共通")
        common.grid(row=1, column=0, columnspan=3, sticky="ew", padx=4, pady=4)
        common.columnconfigure(1, weight=1)
        self._path_row(common, 0, "出力フォルダ", self.output_var, self._browse_output)
        ttk.Label(common, text="空欄でプロジェクト直下の output").grid(row=0, column=3, sticky="w", padx=8)
        self.common_frame = common

        self.catalog_frame = ttk.LabelFrame(frame, text="カタログ PDF")
        self.catalog_frame.grid(row=2, column=0, columnspan=3, sticky="ew", padx=4, pady=4)
        self.catalog_frame.columnconfigure(1, weight=1)
        self._path_row(self.catalog_frame, 0, "入力フォルダ", self.input_var, self._browse_input)
        ttk.Label(self.catalog_frame, text="メーカー").grid(row=1, column=0, sticky="w", padx=8, pady=4)
        vendors = [""] + load_vendor_names()
        self.vendor_box = ttk.Combobox(self.catalog_frame, textvariable=self.vendor_var, values=vendors)
        self.vendor_box.grid(row=1, column=1, sticky="ew", padx=4, pady=4)
        ttk.Label(self.catalog_frame, text="空欄で全対象").grid(row=1, column=2, sticky="w", padx=8)
        self._path_row(self.catalog_frame, 2, "PDF（任意）", self.pdf_var, self._browse_pdf, browse_text="参照")
        self._entry_row(self.catalog_frame, 3, "ページ（例: 234,243）", self.pages_var)
        self._entry_row(self.catalog_frame, 4, "最大ページ数", self.max_pages_var)
        flags = ttk.Frame(self.catalog_frame)
        flags.grid(row=5, column=0, columnspan=3, sticky="w", padx=8, pady=4)
        self.dry_run_check = ttk.Checkbutton(flags, text="候補ページだけ確認 (--dry-run)", variable=self.dry_run_var)
        self.force_check = ttk.Checkbutton(flags, text="キャッシュを無視 (--force)", variable=self.force_var)
        self.refresh_check = ttk.Checkbutton(flags, text="再抽出 (--refresh)", variable=self.refresh_var)
        self.dry_run_check.pack(side="left", padx=4)
        self.force_check.pack(side="left", padx=4)
        self.refresh_check.pack(side="left", padx=4)

        self.filename_frame = ttk.LabelFrame(frame, text="STEP ファイル名")
        self.filename_frame.grid(row=3, column=0, columnspan=3, sticky="ew", padx=4, pady=4)
        self.filename_frame.columnconfigure(1, weight=1)
        self._path_row(self.filename_frame, 0, "STEP フォルダ", self.step_dir_var, self._browse_step_dir)
        ttk.Label(self.filename_frame, text="メーカー").grid(row=1, column=0, sticky="w", padx=8, pady=4)
        self.filename_vendor_box = ttk.Combobox(self.filename_frame, textvariable=self.vendor_var, values=vendors)
        self.filename_vendor_box.grid(row=1, column=1, sticky="ew", padx=4, pady=4)
        self.filename_force = ttk.Checkbutton(self.filename_frame, text="既存結果を作り直す (--force)", variable=self.force_var)
        self.filename_force.grid(row=2, column=1, sticky="w", padx=4, pady=4)

        llm = ttk.LabelFrame(frame, text="LLM / Ollama（通常は既定値のまま）")
        llm.grid(row=4, column=0, columnspan=3, sticky="ew", padx=4, pady=4)
        llm.columnconfigure(1, weight=1)
        llm.columnconfigure(3, weight=1)
        self._labeled_entry(llm, 0, 0, "URL", self.base_url_var)
        self._labeled_entry(llm, 0, 2, "テキストモデル", self.text_model_var)
        self._labeled_entry(llm, 1, 0, "画像モデル", self.vlm_model_var)
        self.ollama_button = ttk.Button(llm, text="Ollama 接続確認", command=self._check_ollama)
        self.ollama_button.grid(row=1, column=2, columnspan=2, sticky="w", padx=8, pady=4)

        preview = ttk.LabelFrame(frame, text="実行コマンド")
        preview.grid(row=5, column=0, columnspan=3, sticky="ew", padx=4, pady=4)
        preview.columnconfigure(0, weight=1)
        self.preview_entry = ttk.Entry(preview, textvariable=self.preview_var, state="readonly")
        self.preview_entry.grid(row=0, column=0, sticky="ew", padx=6, pady=6)

        buttons = ttk.Frame(frame)
        buttons.grid(row=6, column=0, columnspan=3, sticky="ew", padx=4, pady=4)
        self.run_button = ttk.Button(buttons, text="実行", command=self._start)
        self.stop_button = ttk.Button(buttons, text="中断", command=self._stop_process, state="disabled")
        self.open_button = ttk.Button(buttons, text="output フォルダを開く", command=self._open_output)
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

    def _path_row(self, frame, row, label, variable, command, browse_text="参照"):
        ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", padx=8, pady=4)
        entry = ttk.Entry(frame, textvariable=variable)
        entry.grid(row=row, column=1, sticky="ew", padx=4, pady=4)
        button = ttk.Button(frame, text=browse_text, command=command)
        button.grid(row=row, column=2, padx=8, pady=4)

    def _entry_row(self, frame, row, label, variable):
        ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", padx=8, pady=4)
        ttk.Entry(frame, textvariable=variable).grid(row=row, column=1, sticky="ew", padx=4, pady=4)

    def _labeled_entry(self, frame, row, column, label, variable):
        ttk.Label(frame, text=label).grid(row=row, column=column, sticky="w", padx=8, pady=4)
        ttk.Entry(frame, textvariable=variable).grid(row=row, column=column + 1, sticky="ew", padx=4, pady=4)

    def _browse_input(self):
        initial = self.input_var.get().strip()
        chosen = filedialog.askdirectory(title="カタログフォルダ", initialdir=initial or str(ROOT))
        if chosen:
            self.input_var.set(chosen)

    def _browse_pdf(self):
        initial = self.input_var.get().strip()
        chosen = filedialog.askopenfilename(
            title="カタログ PDF",
            initialdir=initial or str(ROOT),
            filetypes=[("PDF", "*.pdf"), ("すべて", "*.*")],
        )
        if chosen:
            self.pdf_var.set(chosen)

    def _browse_step_dir(self):
        initial = self.step_dir_var.get().strip()
        chosen = filedialog.askdirectory(title="STEP フォルダ", initialdir=initial or str(ROOT))
        if chosen:
            self.step_dir_var.set(chosen)

    def _browse_output(self):
        initial = self.output_var.get().strip()
        chosen = filedialog.askdirectory(title="出力フォルダ", initialdir=initial or str(OUTPUT_DIR if OUTPUT_DIR.is_dir() else ROOT))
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
                messagebox.showerror("入力エラー", "出力フォルダにはフォルダを指定してください。")
                return False
        if mode == MODE_CATALOG:
            folder = self.input_var.get().strip()
            if not folder:
                messagebox.showerror("入力エラー", "カタログフォルダを選んでください。")
                return False
            if not Path(folder).is_dir():
                messagebox.showerror("入力エラー", "カタログフォルダがありません。入力フォルダを選び直してください。")
                return False
            pages = self.pages_var.get().strip()
            if pages:
                for item in pages.split(","):
                    item = item.strip()
                    if item and not item.isdigit():
                        messagebox.showerror("入力エラー", "ページは 234,243 のように数字で指定してください。")
                        return False
            max_pages = self.max_pages_var.get().strip()
            if max_pages and not max_pages.isdigit():
                messagebox.showerror("入力エラー", "最大ページ数は整数で指定してください。")
                return False
        elif mode == MODE_FILENAMES:
            folder = self.step_dir_var.get().strip()
            if not folder:
                messagebox.showerror("入力エラー", "STEP フォルダを選んでください。")
                return False
            if not Path(folder).is_dir():
                messagebox.showerror("入力エラー", "STEP フォルダがありません。STEP フォルダを選び直してください。")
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
        self.status_var.set("実行中")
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
            self.log_queue.put(("line", "起動できませんでした: {}".format(error)))
            self.log_queue.put(("done", 1))

    def _drain_log(self):
        try:
            while True:
                kind, payload = self.log_queue.get_nowait()
                if kind == "line":
                    self._append_log(payload)
                else:
                    self.status_var.set("終了コード {}".format(payload))
                    self._append_log("終了コード {}".format(payload))
                    self._set_running(False)
                    self.process = None
        except queue.Empty:
            pass
        self.root.after(100, self._drain_log)

    def _stop_process(self):
        if self.process is not None:
            self._append_log("中断しています")
            stop_process_tree(self.process)

    def _check_ollama(self):
        ok, message = check_ollama(self.base_url_var.get())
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
            if not messagebox.askyesno("確認", "処理中です。中断して閉じますか。"):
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
