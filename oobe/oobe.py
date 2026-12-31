"""Agent Next Pro 专用首次启动向导（OOBE）。

只给 Pro 用：深色青绿配色、Pro 品牌文案、只放行 Pro；不再带 Flash 的入口。
（Flash 仍用 beacon-ai/oobe 或根目录里原来那份，不要拿这个文件去替换它们。）
"""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk

PRODUCT_NAME = "Agent Next Pro"
APP_NAME = PRODUCT_NAME

# 配色和 Pro 的「深色（默认）」主题保持一致
COLORS = {
    "bg": "#0f1418",
    "panel": "#151c22",
    "panel2": "#1b242c",
    "panel3": "#243039",
    "border": "#2b3842",
    "text": "#e6edf3",
    "muted": "#8b9aa7",
    "faint": "#5f6d79",
    "accent": "#3fb6a8",
    "accent_hover": "#58cbbb",
    "on_accent": "#0b1f1c",
    "ok": "#6fe0c0",
    "code_bg": "#0b1014",
    "code_text": "#d4e2ec",
    "danger": "#ef7b72",
}

TEXT = {
    "zh": {
        "title": "欢迎使用 Agent Next Pro",
        "welcome": "欢迎使用 Agent Next Pro。首次启动需要完成以下基本设置。",
        "pro_tag": "Pro · 多标签 · HARNESS · SQLite 存储 · 聊天记录编辑器",
        "language": "语言 / Language",
        "next": "下一步",
        "back": "上一步",
        "finish": "完成",
        "font": "界面字号",
        "font_hint": "可选 9 至 14 号，请选择适合您的界面字号。",
        "python": "运行环境",
        "check": "重新检测",
        "install": "安装或修复依赖",
        "ready": "运行环境检测正常。",
        "missing": "缺少：",
        "no_python": "未检测到 Python。请安装 3.10 或更高版本，并在安装时勾选 Add to PATH。",
        "download": "打开 Python 下载页面",
        "done": "感谢您使用 {product}。",
        "launch": "启动 Agent Next Pro",
        "launch_pro": "启动 Agent Next Pro",
        "summary": "语言：{lang}　字号：{font}",
        "installing": "正在安装依赖，请稍候……",
        "install_done": "依赖安装完成。",
        "install_fail": "依赖安装失败，请查看下方输出。",
        "frozen": "内置 Python {version}（由 exe 自带，无需另行安装）",
        "copying": "正在复制 Agent Next Pro 的文件…",
        "copy_done": "文件复制完成，Agent Next Pro 已经就绪。",
        "copy_fail": "复制失败，请检查磁盘空间和权限。",
        "copy_skip": "已存在，没有覆盖。",
        "close": "关闭",
        "copy_step": "正在准备 Agent Next Pro",
        "copy_hint": "首次启动会把 Agent Next Pro 释放到当前目录（exe 版就是 AgentNextPro.exe 和它旁边的 _internal）。已有的 data 文件夹不会动。",
        "skip_old": "老用户：已保留原来的设置和数据。",
        "exists": "目录里已经有 AgentNextPro，向导不会覆盖它；它的 data 也不会动。",
        "pro_only": "这个向导只负责 Agent Next Pro。",
    },
    "en": {
        "title": "Welcome to Agent Next Pro",
        "welcome": "Welcome to Agent Next Pro. Please complete the initial setup.",
        "pro_tag": "Pro · tabs · HARNESS · SQLite storage · transcript editor",
        "language": "Language / 语言",
        "next": "Next",
        "back": "Back",
        "finish": "Finish",
        "font": "Font size",
        "font_hint": "Choose a font size between 9 and 14.",
        "python": "Runtime",
        "check": "Check again",
        "install": "Install or repair dependencies",
        "ready": "Environment check passed.",
        "missing": "Missing: ",
        "no_python": "Python was not found. Please install 3.10 or later and enable Add to PATH.",
        "download": "Open Python downloads",
        "done": "Thank you for using {product}.",
        "launch": "Start Agent Next Pro",
        "launch_pro": "Start Agent Next Pro",
        "summary": "Language: {lang}　Font: {font}",
        "installing": "Installing dependencies, please wait…",
        "install_done": "Dependencies installed.",
        "install_fail": "Dependency installation failed. See output below.",
        "frozen": "Bundled Python {version} (included with the exe)",
        "copying": "Copying Agent Next Pro files…",
        "copy_done": "Files copied. Agent Next Pro is ready.",
        "copy_fail": "Copy failed. Please check disk space and permissions.",
        "copy_skip": " already exists and was not overwritten.",
        "close": "Close",
        "copy_step": "Preparing Agent Next Pro",
        "copy_hint": "The first launch unpacks Agent Next Pro into this folder (the exe build is AgentNextPro.exe plus its _internal folder). An existing data folder is left untouched.",
        "skip_old": "Returning user: existing settings and data are kept.",
        "exists": "AgentNextPro already exists here; the wizard will not overwrite it or its data.",
        "pro_only": "This wizard only sets up Agent Next Pro.",
    },
}


def data_dir_for(exe_dir: Path) -> Path:
    return exe_dir / "data"


def read_json(path: Path, default: dict) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default
    return value if isinstance(value, dict) else default


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def python_report(project: Path) -> tuple[bool, str]:
    if getattr(sys, "frozen", False):
        return True, TEXT["zh"]["frozen"].format(version=sys.version.split()[0])
    python = shutil.which("python") or shutil.which("py")
    if not python:
        return False, TEXT["zh"]["no_python"]
    try:
        version = subprocess.run(
            [python, "-V"], capture_output=True, text=True, timeout=10
        ).stdout.strip() or subprocess.run(
            [python, "-V"], capture_output=True, text=True, timeout=10
        ).stderr.strip()
    except (OSError, subprocess.SubprocessError):
        version = "Python"
    modules = []
    for module in ("tkinter", "PySide6", "httpx", "markdown"):
        code = f"import {module}"
        try:
            result = subprocess.run(
                [python, "-c", code], capture_output=True, timeout=15
            )
            modules.append(f"{module}: {'OK' if result.returncode == 0 else 'missing'}")
        except (OSError, subprocess.SubprocessError):
            modules.append(f"{module}: unknown")
    return True, f"{python}\n{version}\n" + "\n".join(modules)


class Oobe(tk.Tk):
    def __init__(self, data_dir: Path, project: Path | None = None):
        super().__init__()
        self.data_dir = data_dir
        self.project = project or data_dir.parent
        self.language = "zh"
        self.font_size = 10
        self.step = 0
        self.payload = self._find_payload()
        self.product = PRODUCT_NAME
        self.copied = False
        self.steps = 4 if self.payload else 3
        self.title(APP_NAME)
        self.geometry("620x450")
        self.resizable(False, False)
        self.configure(bg=COLORS["bg"])
        self._build()
        self._render()

    def tr(self, key: str) -> str:
        return TEXT[self.language].get(key, key)

    def _build(self) -> None:
        # 顶栏：产品名 + PRO 徽标
        bar = tk.Frame(self, bg=COLORS["panel"], padx=18, pady=12)
        bar.pack(fill="x")
        tk.Label(
            bar, text="Agent Next", bg=COLORS["panel"], fg=COLORS["text"],
            font=("Microsoft YaHei UI", 14, "bold"), anchor="w",
        ).pack(side="left")
        tk.Label(
            bar, text=" PRO ", bg=COLORS["panel2"], fg=COLORS["accent"],
            font=("Microsoft YaHei UI", 9, "bold"), padx=6, pady=2,
        ).pack(side="left", padx=(8, 0), pady=(3, 0))
        self.header = tk.Label(
            self, text="", bg=COLORS["panel2"], fg=COLORS["accent"],
            font=("Microsoft YaHei UI", 11, "bold"), anchor="w", padx=18, pady=8,
        )
        self.header.pack(fill="x")
        self.body = tk.Frame(self, bg=COLORS["bg"], padx=20, pady=16)
        self.body.pack(fill="both", expand=True)
        self.footer = tk.Frame(self, bg=COLORS["bg"], padx=20, pady=12)
        self.footer.pack(fill="x")
        self.back_btn = tk.Button(
            self.footer, text="", command=self._back, relief="flat",
            bg=COLORS["panel2"], fg=COLORS["text"], activebackground=COLORS["panel3"],
            activeforeground=COLORS["text"], padx=14, pady=6, bd=0,
            highlightthickness=0,
        )
        self.next_btn = tk.Button(
            self.footer, text="", command=self._next, relief="flat",
            bg=COLORS["accent"], fg=COLORS["on_accent"], activebackground=COLORS["accent_hover"],
            activeforeground=COLORS["on_accent"], padx=16, pady=6, bd=0,
            highlightthickness=0, font=("Microsoft YaHei UI", 9, "bold"),
        )
        self.back_btn.pack(side="left")
        self.next_btn.pack(side="right")
        self.brand_label = tk.Label(
            self.footer, text="Agent Next Pro · FuCube · fucu.be", bg=COLORS["bg"],
            fg=COLORS["faint"], font=("Microsoft YaHei UI", 8),
        )
        self.brand_label.pack(side="left", padx=(12, 0))

    def _clear(self) -> None:
        for child in self.body.winfo_children():
            child.destroy()

    def _render(self) -> None:
        self._clear()
        self.header.configure(text="  " + self.tr("title"))
        self.back_btn.configure(text=self.tr("back"))
        self.back_btn.configure(state="normal" if self.step > 0 else "disabled")
        last = self.step >= self.steps - 1
        self.next_btn.configure(text=self.tr("finish") if last else self.tr("next"))
        if self.step == 0:
            self._render_language()
        elif self.step == 1:
            self._render_font()
        elif self.step == 2:
            self._render_python()
        else:
            self._render_copy()

    # ---- 第 1 步：语言 ----
    def _render_language(self) -> None:
        tk.Label(
            self.body, text=self.tr("welcome"), bg=COLORS["bg"], fg=COLORS["text"],
            font=("Microsoft YaHei UI", 11), anchor="w",
        ).pack(fill="x", pady=(0, 4))
        tk.Label(
            self.body, text=self.tr("pro_tag"), bg=COLORS["bg"], fg=COLORS["ok"],
            font=("Microsoft YaHei UI", 9), anchor="w",
        ).pack(fill="x", pady=(0, 14))
        tk.Label(
            self.body, text=self.tr("language"), bg=COLORS["bg"], fg=COLORS["muted"],
            anchor="w",
        ).pack(fill="x")
        self.lang_var = tk.StringVar(value="zh" if self.language == "zh" else "en")
        for value, label in (("zh", "中文"), ("en", "English")):
            tk.Radiobutton(
                self.body, text=label, value=value, variable=self.lang_var,
                bg=COLORS["bg"], fg=COLORS["text"], selectcolor=COLORS["panel2"],
                activebackground=COLORS["bg"], activeforeground=COLORS["text"],
                anchor="w", command=self._pick_language, highlightthickness=0,
            ).pack(fill="x", pady=2)
        tk.Label(
            self.body, text=self.tr("pro_only"), bg=COLORS["bg"], fg=COLORS["faint"],
            anchor="w", font=("Microsoft YaHei UI", 8),
        ).pack(fill="x", pady=(14, 0))

    def _pick_language(self) -> None:
        self.language = self.lang_var.get()
        self._render()

    # ---- 第 2 步：字号 ----
    def _render_font(self) -> None:
        tk.Label(
            self.body, text=self.tr("font"), bg=COLORS["bg"], fg=COLORS["text"],
            font=("Microsoft YaHei UI", 11), anchor="w",
        ).pack(fill="x")
        tk.Label(
            self.body, text=self.tr("font_hint"), bg=COLORS["bg"], fg=COLORS["muted"],
            anchor="w",
        ).pack(fill="x", pady=(2, 6))
        self.font_var = tk.IntVar(value=self.font_size)
        scale = tk.Scale(
            self.body, from_=9, to=14, orient="horizontal",
            variable=self.font_var, bg=COLORS["bg"], fg=COLORS["text"],
            troughcolor=COLORS["panel2"], highlightthickness=0, bd=0,
            activebackground=COLORS["accent"],
        )
        scale.pack(fill="x", pady=(6, 4))
        self.preview = tk.Label(
            self.body, text="Aa 你好 Agent Next Pro", bg=COLORS["bg"], fg=COLORS["ok"],
            font=("Microsoft YaHei UI", self.font_size), anchor="w",
        )
        self.preview.pack(fill="x", pady=(6, 0))
        scale.configure(command=lambda value: self._preview(int(float(value))))

    def _preview(self, value: int) -> None:
        self.font_size = value
        self.preview.configure(font=("Microsoft YaHei UI", value))

    # ---- 第 3 步：环境 ----
    def _render_python(self) -> None:
        tk.Label(
            self.body, text=self.tr("python"), bg=COLORS["bg"], fg=COLORS["text"],
            font=("Microsoft YaHei UI", 11), anchor="w",
        ).pack(fill="x")
        self.python_text = tk.Text(
            self.body, height=8, bg=COLORS["code_bg"], fg=COLORS["code_text"], bd=0,
            highlightthickness=0, font=("Cascadia Mono", 9), wrap="word",
            insertbackground=COLORS["text"],
        )
        self.python_text.pack(fill="both", expand=True, pady=(6, 8))
        row = tk.Frame(self.body, bg=COLORS["bg"])
        row.pack(fill="x")
        tk.Button(
            row, text=self.tr("check"), command=self._check_python,
            relief="flat", bg=COLORS["panel2"], fg=COLORS["text"], padx=10, pady=4,
            bd=0, highlightthickness=0, activebackground=COLORS["panel3"],
            activeforeground=COLORS["text"],
        ).pack(side="left")
        tk.Button(
            row, text=self.tr("install"), command=self._install,
            relief="flat", bg=COLORS["panel2"], fg=COLORS["text"], padx=10, pady=4,
            bd=0, highlightthickness=0, activebackground=COLORS["panel3"],
            activeforeground=COLORS["text"],
        ).pack(side="left", padx=(8, 0))
        tk.Button(
            row, text=self.tr("download"), command=self._open_download,
            relief="flat", bg=COLORS["panel2"], fg=COLORS["text"], padx=10, pady=4,
            bd=0, highlightthickness=0, activebackground=COLORS["panel3"],
            activeforeground=COLORS["text"],
        ).pack(side="right")
        self._check_python()

    def _check_python(self) -> None:
        ok, report = python_report(self.project)
        self.python_text.delete("1.0", "end")
        self.python_text.insert("1.0", report)
        if not ok:
            self.python_text.insert("end", "\n\n" + self.tr("no_python"))

    def _open_download(self) -> None:
        import webbrowser

        webbrowser.open("https://www.python.org/downloads/windows/")

    def _install(self) -> None:
        script = self.project / "_boot" / "setup_env.py"
        if not script.exists():
            messagebox.showinfo(APP_NAME, self.tr("ready"))
            return
        python = shutil.which("python") or shutil.which("py")
        if not python:
            messagebox.showwarning(APP_NAME, self.tr("no_python"))
            return
        self.python_text.insert("end", "\n\n" + self.tr("installing") + "\n")
        self.python_text.see("end")

        def run() -> None:
            try:
                process = subprocess.Popen(
                    [python, str(script)],
                    cwd=str(self.project),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )
                assert process.stdout is not None
                for line in process.stdout:
                    self.after(0, self._append_log, line)
                code = process.wait()
                self.after(0, self._append_log, self.tr("install_done") if code == 0 else self.tr("install_fail"))
            except Exception as exc:
                self.after(0, self._append_log, f"{exc}")

        threading.Thread(target=run, daemon=True).start()

    def _append_log(self, line: str) -> None:
        self.python_text.insert("end", line)
        self.python_text.see("end")

    def _auto_run(self) -> None:
        self.step = self.steps - 1
        self._render()

    def _back(self) -> None:
        if self.step > 0:
            self.step -= 1
            self._render()

    def _next(self) -> None:
        if self.step < self.steps - 1:
            self.step += 1
            self._render()
            return
        self._finish()

    # ---- 环境与载荷 ----
    def _detect_product(self) -> str:
        """只做 Pro：不管目录里有什么，这个向导都只认 Agent Next Pro。"""
        return PRODUCT_NAME

    def _has_user_data(self, data: Path) -> bool:
        if (data / "config.json").exists() or (data / "agent_next_pro.db").exists():
            return True
        sessions = data / "sessions"
        return sessions.exists() and any(sessions.glob("*.json"))

    def _find_payload(self) -> Path | None:
        base = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
        for candidate in (
            base / "payload.zip",
            base / "_internal" / "payload.zip",
            self.project / "payload.zip",
        ):
            if candidate.exists():
                return candidate
        return None

    # ---- 第 4 步：复制文件 ----
    def _render_copy(self) -> None:
        tk.Label(
            self.body, text=self.tr("copying"), bg=COLORS["bg"], fg=COLORS["text"],
            font=("Microsoft YaHei UI", 11), anchor="w",
        ).pack(fill="x")
        tk.Label(
            self.body, text=self.tr("copy_hint"), bg=COLORS["bg"], fg=COLORS["muted"],
            anchor="w", justify="left", wraplength=570,
        ).pack(fill="x", pady=(4, 10))
        self.copy_label = tk.Label(
            self.body, text="0%", bg=COLORS["bg"], fg=COLORS["muted"], anchor="w",
        )
        self.copy_label.pack(fill="x", pady=(6, 4))
        self.copy_bar = ttk.Progressbar(self.body, maximum=100)
        self.copy_bar.pack(fill="x")
        self.copy_status = tk.Label(
            self.body, text="", bg=COLORS["bg"], fg=COLORS["ok"], anchor="w", wraplength=560,
            justify="left",
        )
        self.copy_status.pack(fill="x", pady=(8, 0))
        self.next_btn.configure(state="disabled")
        self.back_btn.configure(state="disabled")
        self._copy_queue: queue.Queue = queue.Queue()
        threading.Thread(target=self._extract, daemon=True).start()
        self.after(100, self._poll_copy)

    def _extract(self) -> None:
        import zipfile

        try:
            assert self.payload is not None
            with zipfile.ZipFile(self.payload) as archive:
                root = self.project.resolve()
                existing = {
                    name
                    for name in ("AgentNextPro",)
                    if (root / name).exists()
                }
                self.skipped_existing = existing
                members = [
                    m
                    for m in archive.infolist()
                    if not m.is_dir()
                    and m.filename.split("/")[0] not in existing
                ]
                total = sum(max(1, m.file_size) for m in members) or 1
                done = 0
                for member in members:
                    target = (root / member.filename).resolve()
                    if not str(target).startswith(str(root)):
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(member) as src, open(target, "wb") as dst:
                        while True:
                            chunk = src.read(1024 * 256)
                            if not chunk:
                                break
                            dst.write(chunk)
                    done += max(1, member.file_size)
                    percent = int(done * 100 / total)
                    self._copy_queue.put(("progress", percent))
            self._copy_queue.put(("done", None))
        except Exception as exc:
            self._copy_queue.put(("error", str(exc)))

    def _poll_copy(self) -> None:
        finished = False
        while True:
            try:
                kind, value = self._copy_queue.get_nowait()
            except queue.Empty:
                break
            if kind == "progress":
                self._copy_progress(int(value))
            elif kind == "done":
                self._copy_done()
                finished = True
            elif kind == "error":
                self._copy_failed(str(value))
                finished = True
        if not finished:
            self.after(100, self._poll_copy)

    def _copy_progress(self, percent: int) -> None:
        self.copy_bar.configure(value=percent)
        self.copy_label.configure(text=f"{percent}%")

    def _copy_done(self) -> None:
        self.copied = True
        self.copy_bar.configure(value=100)
        self.copy_label.configure(text="100%")
        note = self.tr("copy_done")
        if getattr(self, "skipped_existing", None):
            note += "\n" + self.tr("exists")
        self.copy_status.configure(text=note)
        try:
            if self.payload is not None and not getattr(self, "skipped_existing", None):
                self.payload.unlink(missing_ok=True)
        except OSError:
            pass
        self._write_settings()
        self._render_launch()

    def _copy_failed(self, message: str) -> None:
        self.copy_status.configure(text=f"{self.tr('copy_fail')}\n{message}", fg=COLORS["danger"])
        self.next_btn.configure(state="normal")
        self.back_btn.configure(state="normal")

    def _write_settings(self) -> None:
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        # 只写 Pro 的数据目录，不碰任何 Flash 目录。
        targets = []
        pro_data = self.project / "AgentNextPro" / "data"
        if (self.project / "AgentNextPro").exists():
            targets.append(pro_data)
        if not targets:
            targets.append(self.data_dir)
        for data in targets:
            usage = read_json(data / "usage.json", {"launches": 0})
            try:
                launches = int(usage.get("launches") or 0)
            except (TypeError, ValueError):
                launches = 0
            if self._has_user_data(data):
                # 老用户：只补一个启动计数，别碰配置
                if launches < 1:
                    usage["launches"] = 1
                    usage["first_run_at"] = usage.get("first_run_at") or now
                    write_json(data / "usage.json", usage)
                continue
            write_json(
                data / "oobe.json",
                {
                    "language": self.language,
                    "font_size": self.font_size,
                    "pending": True,
                    "product": "pro",
                    "completed_at": now,
                },
            )
            usage["launches"] = max(1, launches)
            usage["first_run_at"] = usage.get("first_run_at") or now
            write_json(data / "usage.json", usage)

    # ---- 完成页：只放 Pro ----
    def _render_launch(self) -> None:
        self._clear()
        self.header.configure(text="  " + self.tr("title"))
        tk.Label(
            self.body, text=self.tr("done").format(product=self.product),
            bg=COLORS["bg"], fg=COLORS["text"],
            font=("Microsoft YaHei UI", 11), anchor="w",
        ).pack(fill="x", pady=(0, 8))
        tk.Label(
            self.body, text=self.tr("pro_tag"), bg=COLORS["bg"], fg=COLORS["ok"],
            font=("Microsoft YaHei UI", 9), anchor="w",
        ).pack(fill="x", pady=(0, 12))
        tk.Label(
            self.body, text=self.tr("pro_only"), bg=COLORS["bg"], fg=COLORS["muted"],
            anchor="w", justify="left", wraplength=560,
        ).pack(fill="x", pady=(0, 12))
        row = tk.Frame(self.body, bg=COLORS["bg"])
        row.pack(fill="x")
        pro = self.project / "AgentNextPro" / "AgentNextPro.exe"
        if pro.exists():
            tk.Button(
                row, text=self.tr("launch_pro"), command=lambda: self._launch(pro),
                relief="flat", bg=COLORS["accent"], fg=COLORS["on_accent"], padx=14, pady=6,
                bd=0, highlightthickness=0, activebackground=COLORS["accent_hover"],
                activeforeground=COLORS["on_accent"], font=("Microsoft YaHei UI", 9, "bold"),
            ).pack(side="left")
        else:
            tk.Button(
                row, text=self.tr("launch_pro"), command=self._launch_app,
                relief="flat", bg=COLORS["accent"], fg=COLORS["on_accent"], padx=14, pady=6,
                bd=0, highlightthickness=0, activebackground=COLORS["accent_hover"],
                activeforeground=COLORS["on_accent"], font=("Microsoft YaHei UI", 9, "bold"),
            ).pack(side="left")
        tk.Button(
            row, text=self.tr("close"), command=self.destroy,
            relief="flat", bg=COLORS["panel2"], fg=COLORS["text"], padx=14, pady=6,
            bd=0, highlightthickness=0, activebackground=COLORS["panel3"],
            activeforeground=COLORS["text"],
        ).pack(side="right")
        self.back_btn.pack_forget()
        self.next_btn.pack_forget()

    def _launch(self, exe: Path) -> None:
        subprocess.Popen([str(exe)], cwd=str(exe.parent))
        self.destroy()

    def _finish(self) -> None:
        if self.payload and not self.copied:
            self.step = 3
            self._render()
            return
        self._write_settings()
        self._render_launch()

    def _launch_app(self) -> None:
        exe = self.project / "AgentNextPro" / "AgentNextPro.exe"
        if exe.exists():
            subprocess.Popen([str(exe)], cwd=str(exe.parent))
        else:
            run_py = self.project / "_boot" / "run.py"
            python = shutil.which("python") or shutil.which("py")
            if run_py.exists() and python:
                subprocess.Popen([python, str(run_py)], cwd=str(self.project))
        self.destroy()


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Agent Next Pro OOBE")
    parser.add_argument("--data-dir", default="")
    parser.add_argument("--project", default="")
    parser.add_argument("--auto", action="store_true")
    args = parser.parse_args()
    base = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
    packed = (base / "payload.zip").exists() or (base / "_internal" / "payload.zip").exists()
    project = Path(args.project) if args.project else (base.parent if packed else base)
    data_dir = Path(args.data_dir) if args.data_dir else data_dir_for(project)
    app = Oobe(data_dir, project)
    if args.auto:
        app.after(200, app._auto_run)
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
