"""媒体生成对话框：图片生成 / 绘画、文字生视频、图片生视频。

只负责界面与线程调度，网络请求全部在 :mod:`pro.media` 中完成。配置读写
``parent.db`` 的 settings 表，键如下：

``image_base_url`` / ``image_api_key`` / ``image_model`` /
``video_base_url`` / ``video_api_key`` / ``video_model`` / ``media_output_dir``
"""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import media
from ..i18n import t, translate_qt_tree

DEFAULT_IMAGE_MODEL = "gpt-image-1"
DEFAULT_VIDEO_MODEL = "sora-2"

DIALOG_TITLE = "媒体生成 · 绘画与视频"

PROMPT_PLACEHOLDERS = {
    "image": "描述你想要的画面，例如：一只戴着宇航头盔的橘猫漂浮在星云中，电影级光照，超清细节",
    "text_video": "描述视频内容、镜头与氛围，例如：海边日落，镜头缓慢推近，海浪拍打礁石，电影质感",
    "image_video": "描述画面如何动起来，例如：让画面中的云缓缓流动，镜头缓慢推近，暖色夕阳光影",
}

IMAGE_FILTER = "图片文件 (*.png *.jpg *.jpeg *.webp *.bmp);;所有文件 (*.*)"


class MediaDialog(QDialog):
    """媒体生成对话框。构造参数 ``parent`` 为 MainWindow（需有 ``.db`` 与 ``.data_dir``）。"""

    result_signal = Signal(object)
    log_signal = Signal(str, str)

    def __init__(self, parent):
        # parent 通常是 MainWindow（QWidget 子类）；测试也可能传入只带 .db /
        # .data_dir 的普通对象，此时不作为 Qt 父对象，但仍保留引用用于读写设置。
        super().__init__(parent if isinstance(parent, QWidget) else None)
        self.parent_window = parent
        self.db = getattr(parent, "db", None)
        data_dir = Path(getattr(parent, "data_dir", Path.cwd()))
        self._default_output_dir = str(data_dir / "media")

        # 后台任务状态
        self.stop_event: threading.Event | None = None
        self._busy = False
        self._closing = False
        self._run_token = 0
        self._worker: threading.Thread | None = None
        self._last_kind = "image"
        self._last_output_dir = ""
        self.result_paths: list[str] = []

        self.setWindowTitle(t(DIALOG_TITLE))
        self.resize(760, 620)
        self.setMinimumSize(680, 560)

        self.result_signal.connect(self._on_result)
        self.log_signal.connect(self._on_log)

        self._build_ui()
        self._load_settings()
        self._on_kind_changed()

    # ------------------------------------------------------------------ UI --
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        header = QLabel(t(DIALOG_TITLE))
        header.setObjectName("Title")
        layout.addWidget(header)

        # --- 生成内容 ---
        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.kind_combo = QComboBox(self)
        self.kind_combo.setObjectName("mediaKindCombo")
        for kind, label in media.MEDIA_KINDS:
            self.kind_combo.addItem(t(label), kind)
        self.kind_combo.currentIndexChanged.connect(self._on_kind_changed)
        form.addRow(t("功能"), self.kind_combo)

        self.prompt_edit = QPlainTextEdit(self)
        self.prompt_edit.setObjectName("mediaPromptEdit")
        self.prompt_edit.setPlaceholderText(t(PROMPT_PLACEHOLDERS["image"]))
        self.prompt_edit.setMinimumHeight(96)
        self.prompt_edit.setMaximumHeight(140)
        form.addRow(t("提示词"), self.prompt_edit)

        layout.addLayout(form)

        # --- 参考图片行（仅图片生视频时显示）---
        self.reference_row = QWidget(self)
        self.reference_row.setObjectName("mediaReferenceRow")
        ref_layout = QHBoxLayout(self.reference_row)
        ref_layout.setContentsMargins(0, 0, 0, 0)
        ref_layout.setSpacing(8)
        ref_label = QLabel(t("参考图片"), self.reference_row)
        ref_label.setMinimumWidth(68)
        ref_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.reference_edit = QLineEdit(self.reference_row)
        self.reference_edit.setObjectName("mediaReferenceEdit")
        self.reference_edit.setPlaceholderText(
            t("选择一张本地图片，将基于它生成视频（png / jpg / jpeg / webp / bmp）")
        )
        self.browse_reference_btn = QPushButton(t("选择图片"), self.reference_row)
        self.browse_reference_btn.setObjectName("mediaBrowseReferenceBtn")
        self.browse_reference_btn.clicked.connect(self._choose_reference_image)
        ref_layout.addWidget(ref_label)
        ref_layout.addWidget(self.reference_edit, 1)
        ref_layout.addWidget(self.browse_reference_btn)
        self.reference_row.setVisible(False)
        layout.addWidget(self.reference_row)
        # 兼容可能的别名
        self.reference_image_row = self.reference_row
        self.reference_path_edit = self.reference_edit
        self.choose_reference_btn = self.browse_reference_btn

        # --- 输出目录 ---
        out_row = QHBoxLayout()
        out_row.setContentsMargins(0, 0, 0, 0)
        out_row.setSpacing(8)
        out_label = QLabel(t("输出目录"), self)
        out_label.setMinimumWidth(68)
        out_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.output_dir_edit = QLineEdit(self)
        self.output_dir_edit.setObjectName("mediaOutputDirEdit")
        self.output_dir_edit.setPlaceholderText(self._default_output_dir)
        self.browse_output_btn = QPushButton(t("选择目录"), self)
        self.browse_output_btn.setObjectName("mediaBrowseOutputBtn")
        self.browse_output_btn.clicked.connect(self._choose_output_dir)
        out_row.addWidget(out_label)
        out_row.addWidget(self.output_dir_edit, 1)
        out_row.addWidget(self.browse_output_btn)
        layout.addLayout(out_row)
        self.choose_output_btn = self.browse_output_btn

        # --- 接口配置 ---
        self.config_group = QGroupBox(t("接口配置"), self)
        self.config_group.setObjectName("mediaConfigGroup")
        grid = QGridLayout(self.config_group)
        grid.setContentsMargins(14, 12, 14, 12)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)

        self.image_base_url_edit = self._make_edit(
            "mediaImageBaseUrlEdit",
            placeholder="https://api.openai.com/v1 或 https://api.x.ai/v1（也可直接填到 /images/generations）",
        )
        self.image_api_key_edit = self._make_edit(
            "mediaImageApiKeyEdit", placeholder="sk-...", password=True
        )
        self.image_model_edit = self._make_edit(
            "mediaImageModelEdit", placeholder=DEFAULT_IMAGE_MODEL
        )
        self.video_base_url_edit = self._make_edit(
            "mediaVideoBaseUrlEdit",
            placeholder="https://api.openai.com/v1（Sora）或 https://api.x.ai/v1（xAI）",
        )
        self.video_api_key_edit = self._make_edit(
            "mediaVideoApiKeyEdit", placeholder="sk-...", password=True
        )
        self.video_model_edit = self._make_edit(
            "mediaVideoModelEdit", placeholder=DEFAULT_VIDEO_MODEL
        )

        grid.addWidget(self._form_label(t("图片接口地址")), 0, 0)
        grid.addWidget(self.image_base_url_edit, 0, 1, 1, 3)
        grid.addWidget(self._form_label(t("图片 API Key")), 1, 0)
        grid.addWidget(self.image_api_key_edit, 1, 1)
        grid.addWidget(self._form_label(t("图片模型")), 1, 2)
        grid.addWidget(self.image_model_edit, 1, 3)
        grid.addWidget(self._form_label(t("视频接口地址")), 2, 0)
        grid.addWidget(self.video_base_url_edit, 2, 1, 1, 3)
        grid.addWidget(self._form_label(t("视频 API Key")), 3, 0)
        grid.addWidget(self.video_api_key_edit, 3, 1)
        grid.addWidget(self._form_label(t("视频模型")), 3, 2)
        grid.addWidget(self.video_model_edit, 3, 3)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        grid.setColumnMinimumWidth(0, 96)
        grid.setColumnMinimumWidth(2, 68)

        self.config_hint = QLabel(
            t(
                "图片接口兼容 OpenAI / xAI 等 /images/generations 风格；视频接口会按地址自动识别 "
                "OpenAI Sora（/videos）或 xAI（/videos/generations）。密钥仅保存在本机设置中。"
            ),
            self.config_group,
        )
        self.config_hint.setObjectName("Muted")
        self.config_hint.setWordWrap(True)
        grid.addWidget(self.config_hint, 4, 0, 1, 4)
        layout.addWidget(self.config_group)

        # --- 操作按钮 ---
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.save_btn = QPushButton(t("保存配置"), self)
        self.save_btn.setObjectName("mediaSaveConfigBtn")
        self.save_btn.clicked.connect(self._save_config_clicked)
        actions.addWidget(self.save_btn)

        self.progress_label = QLabel(t("正在生成…"), self)
        self.progress_label.setObjectName("Muted")
        self.progress_label.setVisible(False)
        actions.addWidget(self.progress_label)
        actions.addStretch(1)

        self.cancel_btn = QPushButton(t("取消生成"), self)
        self.cancel_btn.setObjectName("mediaCancelBtn")
        self.cancel_btn.setVisible(False)
        self.cancel_btn.clicked.connect(self._cancel_generation)
        actions.addWidget(self.cancel_btn)

        self.generate_btn = QPushButton(t("开始生成"), self)
        self.generate_btn.setObjectName("Primary")
        self.generate_btn.setMinimumWidth(120)
        self.generate_btn.clicked.connect(self._start_generate)
        actions.addWidget(self.generate_btn)
        layout.addLayout(actions)

        # --- 状态 ---
        self.status_label = QLabel("", self)
        self.status_label.setObjectName("mediaStatusLabel")
        self.status_label.setWordWrap(True)
        self.status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.status_label.setVisible(False)
        layout.addWidget(self.status_label)

        # --- 结果区 ---
        self.result_group = QGroupBox(t("生成结果"), self)
        self.result_group.setObjectName("mediaResultGroup")
        result_layout = QVBoxLayout(self.result_group)
        result_layout.setContentsMargins(14, 10, 14, 12)
        result_layout.setSpacing(8)

        self.result_list = QListWidget(self.result_group)
        self.result_list.setObjectName("mediaResultList")
        self.result_list.setMinimumHeight(64)
        self.result_list.setMaximumHeight(120)
        self.result_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.result_list.setToolTip(t("生成的本地文件"))
        result_layout.addWidget(self.result_list)

        self.preview_label = QLabel(self.result_group)
        self.preview_label.setObjectName("mediaPreviewLabel")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setMaximumWidth(380)
        self.preview_label.setMaximumHeight(200)
        self.preview_label.setMinimumHeight(0)
        self.preview_label.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum
        )
        self.preview_label.setVisible(False)
        result_layout.addWidget(self.preview_label, 0, Qt.AlignmentFlag.AlignLeft)

        result_actions = QHBoxLayout()
        result_actions.setSpacing(8)
        self.result_hint = QLabel(
            t("生成完成后，本地文件路径会显示在这里。"), self.result_group
        )
        self.result_hint.setObjectName("Muted")
        self.result_hint.setWordWrap(True)
        result_actions.addWidget(self.result_hint, 1)
        self.open_folder_btn = QPushButton(t("打开所在文件夹"), self.result_group)
        self.open_folder_btn.setObjectName("mediaOpenFolderBtn")
        self.open_folder_btn.setEnabled(False)
        self.open_folder_btn.clicked.connect(self._open_output_folder)
        result_actions.addWidget(self.open_folder_btn)
        result_layout.addLayout(result_actions)

        layout.addWidget(self.result_group, 1)

        # 别名，便于外部/测试引用
        self.save_config_btn = self.save_btn
        self.start_btn = self.generate_btn
        self.kind_selector = self.kind_combo
        self.action_combo = self.kind_combo

        translate_qt_tree(self)

    def _make_edit(
        self, object_name: str, *, placeholder: str = "", password: bool = False
    ) -> QLineEdit:
        edit = QLineEdit(self)
        edit.setObjectName(object_name)
        edit.setPlaceholderText(t(placeholder))
        if password:
            edit.setEchoMode(QLineEdit.EchoMode.Password)
        return edit

    def _form_label(self, text: str) -> QLabel:
        label = QLabel(text, self)
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return label

    # ------------------------------------------------------------- settings --
    def _get_setting(self, key: str, default: str = "") -> str:
        if self.db is None:
            return default
        try:
            value = self.db.get_setting(key, default)
        except Exception:
            return default
        if value is None:
            return default
        return str(value)

    def _load_settings(self) -> None:
        self.image_base_url_edit.setText(self._get_setting("image_base_url", ""))
        self.image_api_key_edit.setText(self._get_setting("image_api_key", ""))
        self.image_model_edit.setText(
            self._get_setting("image_model", DEFAULT_IMAGE_MODEL) or DEFAULT_IMAGE_MODEL
        )
        self.video_base_url_edit.setText(self._get_setting("video_base_url", ""))
        self.video_api_key_edit.setText(self._get_setting("video_api_key", ""))
        self.video_model_edit.setText(
            self._get_setting("video_model", DEFAULT_VIDEO_MODEL) or DEFAULT_VIDEO_MODEL
        )
        output_dir = self._get_setting("media_output_dir", "") or self._default_output_dir
        self.output_dir_edit.setText(output_dir)

    def collect_settings(self) -> dict:
        """读取界面上当前填写的配置，返回可直接传给 ``pro.media`` 的 settings dict。"""
        output_dir = self.output_dir_edit.text().strip() or self._default_output_dir
        return {
            "image_base_url": self.image_base_url_edit.text().strip(),
            "image_api_key": self.image_api_key_edit.text().strip(),
            "image_model": self.image_model_edit.text().strip() or DEFAULT_IMAGE_MODEL,
            "video_base_url": self.video_base_url_edit.text().strip(),
            "video_api_key": self.video_api_key_edit.text().strip(),
            "video_model": self.video_model_edit.text().strip() or DEFAULT_VIDEO_MODEL,
            "output_dir": output_dir,
            "video_output_dir": output_dir,
            "media_output_dir": output_dir,
        }

    _collect_settings = collect_settings

    def save_config(self) -> None:
        """把界面上的全部配置写入 ``parent.db``（settings 表）。"""
        if self.db is None:
            self._set_status("无法保存配置：数据库不可用", error=True)
            return
        values = {
            "image_base_url": self.image_base_url_edit.text().strip(),
            "image_api_key": self.image_api_key_edit.text().strip(),
            "image_model": self.image_model_edit.text().strip(),
            "video_base_url": self.video_base_url_edit.text().strip(),
            "video_api_key": self.video_api_key_edit.text().strip(),
            "video_model": self.video_model_edit.text().strip(),
            "media_output_dir": self.output_dir_edit.text().strip(),
        }
        try:
            for key, value in values.items():
                self.db.set_setting(key, value)
        except Exception as exc:
            self._set_status(f"保存配置失败：{exc}", error=True)
            return
        self._set_status("配置已保存")
        self._log("CONFIG", "媒体生成配置已保存")

    def _save_config_clicked(self) -> None:
        self.save_config()

    _save_config = save_config

    # --------------------------------------------------------------- kinds ---
    def current_kind(self) -> str:
        data = self.kind_combo.currentData()
        if not data:
            return "image"
        return str(data)

    def _on_kind_changed(self, index: int | None = None) -> None:
        kind = self.current_kind()
        is_image_video = kind == "image_video"
        self.reference_row.setVisible(is_image_video)
        self.prompt_edit.setPlaceholderText(t(PROMPT_PLACEHOLDERS.get(kind, PROMPT_PLACEHOLDERS["image"])))
        # 保持对话框尺寸稳定
        self.reference_row.updateGeometry()
        self.updateGeometry()

    # ---------------------------------------------------------- file pickers --
    def _choose_reference_image(self) -> None:
        start = self.reference_edit.text().strip()
        if not start:
            start = self._effective_output_dir()
        path, _ = QFileDialog.getOpenFileName(
            self, t("选择参考图片"), start, t(IMAGE_FILTER)
        )
        if path:
            self.reference_edit.setText(path)

    _browse_reference_image = _choose_reference_image

    def _choose_output_dir(self) -> None:
        start = self._effective_output_dir()
        try:
            Path(start).mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        directory = QFileDialog.getExistingDirectory(self, t("选择输出目录"), start)
        if directory:
            self.output_dir_edit.setText(directory)

    _browse_output_dir = _choose_output_dir

    def _effective_output_dir(self) -> str:
        return self.output_dir_edit.text().strip() or self._default_output_dir

    # --------------------------------------------------------------- status ---
    def _set_status(self, text: str, *, error: bool = False) -> None:
        self.status_label.setText(text)
        self.status_label.setVisible(bool(text))
        if error:
            self.status_label.setStyleSheet("color: #e06c75;")
        else:
            self.status_label.setStyleSheet("")

    def status_text(self) -> str:
        return self.status_label.text()

    def is_busy(self) -> bool:
        return self._busy

    is_generating = is_busy

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.generate_btn.setEnabled(not busy)
        self.save_btn.setEnabled(not busy)
        self.progress_label.setVisible(busy)
        self.cancel_btn.setVisible(busy)
        if busy and self.stop_event is not None and self.stop_event.is_set():
            self.cancel_btn.setEnabled(False)
        else:
            self.cancel_btn.setEnabled(True)

    # ------------------------------------------------------------ generation --
    def _validate(self, kind: str, prompt: str) -> tuple[str | None, str]:
        """返回 ``(错误消息或 None, 输出目录)``。"""
        output_dir = self._effective_output_dir()
        if not prompt:
            return "请先输入提示词。", output_dir
        try:
            Path(output_dir).expanduser().mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return f"无法创建输出目录：{exc}", output_dir
        if kind == "image":
            if not self.image_base_url_edit.text().strip():
                return "请先填写图片接口地址（image_base_url），再开始生成。", output_dir
        else:
            if not self.video_base_url_edit.text().strip():
                return "请先填写视频接口地址（video_base_url），再开始生成。", output_dir
            if kind == "image_video":
                ref = self.reference_edit.text().strip()
                if not ref:
                    return "图片生视频需要先选择一张参考图片。", output_dir
                if not ref.lower().startswith(("http://", "https://", "data:")):
                    if not Path(ref).expanduser().is_file():
                        return f"参考图片不存在：{ref}", output_dir
        return None, output_dir

    def _start_generate(self) -> None:
        if self._busy:
            return
        kind = self.current_kind()
        prompt = self.prompt_edit.toPlainText().strip()
        error, output_dir = self._validate(kind, prompt)
        if error:
            self._set_status(error, error=True)
            return

        settings = self.collect_settings()
        settings["output_dir"] = output_dir
        settings["video_output_dir"] = output_dir
        image_path = self.reference_edit.text().strip() if kind == "image_video" else None

        self._run_token += 1
        token = self._run_token
        self._last_kind = kind
        self._last_output_dir = output_dir
        self.stop_event = threading.Event()
        self._set_busy(True)
        self._clear_results()
        self._set_status("正在生成，请稍候…")
        self._log("MEDIA", f"开始生成：{dict(media.MEDIA_KINDS).get(kind, kind)}")

        worker = threading.Thread(
            target=self._run_job,
            args=(token, kind, settings, prompt, image_path),
            name=f"media-{kind}",
            daemon=True,
        )
        self._worker = worker
        worker.start()

    # 别名：便于外部调用 / 测试触发
    start_generation = _start_generate
    _on_generate = _start_generate

    def _run_job(
        self,
        token: int,
        kind: str,
        settings: dict,
        prompt: str,
        image_path: str | None,
    ) -> None:
        """后台线程：只做网络/文件 I/O，不直接碰任何 Qt 控件。"""
        try:
            if kind == "image":
                result = media.generate_image(
                    settings,
                    prompt,
                    size=self._image_size,
                    count=self._image_count,
                    reference_image=None,
                    timeout=self._image_timeout,
                    logger=self._thread_log,
                )
            else:
                result = media.generate_video(
                    settings,
                    prompt,
                    image_path=image_path,
                    duration=self._video_duration,
                    timeout=self._video_timeout,
                    poll_interval=self._video_poll_interval,
                    stop_event=self.stop_event,
                    logger=self._thread_log,
                    style="auto",
                )
            event = {"token": token, "ok": True, "kind": kind, "result": result}
        except media.MediaError as exc:
            event = {"token": token, "ok": False, "kind": kind, "error": str(exc)}
        except Exception as exc:  # pragma: no cover - 防御性兜底
            event = {
                "token": token,
                "ok": False,
                "kind": kind,
                "error": f"{type(exc).__name__}: {exc}",
            }
        try:
            self.result_signal.emit(event)
        except RuntimeError:
            # 对话框已被销毁：静默忽略。
            pass

    # 可在生成前由调用方覆盖（也可直接改属性）
    _image_size = "1024x1024"
    _image_count = 1
    _image_timeout = 300.0
    _video_duration = 5
    _video_timeout = 900.0
    _video_poll_interval = 3.0

    def _thread_log(self, tag: str, text: str) -> None:
        """后台线程的日志回调：经由 Signal 回到主线程。"""
        try:
            self.log_signal.emit(str(tag), str(text))
        except RuntimeError:
            pass

    def _log(self, tag: str, text: str) -> None:
        append = getattr(self.parent_window, "append_log", None)
        if callable(append):
            try:
                append(tag, text)
                return
            except Exception:
                pass
        if tag in ("MEDIA", "CONFIG"):
            return

    def _on_log(self, tag: str, text: str) -> None:
        append = getattr(self.parent_window, "append_log", None)
        if callable(append):
            try:
                append(tag, text)
            except Exception:
                pass

    def _cancel_generation(self) -> None:
        if self.stop_event is not None:
            self.stop_event.set()
        if self._busy:
            self._set_status("正在取消…")
            self.cancel_btn.setEnabled(False)

    def cancel_generation(self) -> None:
        self._cancel_generation()

    def _clear_results(self) -> None:
        self.result_paths = []
        self.result_list.clear()
        self.preview_label.clear()
        self.preview_label.setVisible(False)
        self.preview_label.setPixmap(QPixmap())
        self.open_folder_btn.setEnabled(False)
        self.result_hint.setText(t("生成完成后，本地文件路径会显示在这里。"))

    # ------------------------------------------------------------- results ---
    def _on_result(self, event: object) -> None:
        if not isinstance(event, dict):
            return
        if event.get("token") != self._run_token:
            return  # 过期任务的结果
        kind = str(event.get("kind") or self._last_kind)
        self.stop_event = None
        self._set_busy(False)

        if not event.get("ok"):
            message = str(event.get("error") or "未知错误")
            if message == "已取消生成" or self._closing:
                self._set_status("已取消生成")
                self._log("MEDIA", "媒体生成已取消")
            else:
                self._set_status(f"生成失败：{message}", error=True)
                self._log("MEDIA", f"生成失败：{message}")
            self._worker = None
            return

        result = event.get("result") or {}
        paths = [str(p) for p in (result.get("paths") or [])]
        urls = [str(u) for u in (result.get("urls") or [])]
        self.result_paths = paths
        self.result_list.clear()
        for path in paths:
            self.result_list.addItem(path)
        if paths:
            self.open_folder_btn.setEnabled(True)
            self.result_hint.setText(
                t("已生成 {count} 个文件，保存在：{folder}").format(
                    count=len(paths), folder=str(Path(paths[0]).parent)
                )
            )
        else:
            self.result_hint.setText(t("生成完成，但服务端没有返回文件。"))

        if kind == "image" and paths:
            self._show_preview(paths)
        else:
            self.preview_label.setVisible(False)

        style = result.get("style") or ""
        message = f"生成完成，已保存 {len(paths)} 个文件"
        if style:
            message += f"（接口风格：{style}）"
        self._set_status(message)
        self._log("MEDIA", f"{message}：{', '.join(paths)}" + (f" urls={urls}" if urls else ""))
        self._worker = None

    def _show_preview(self, paths: list[str], *, max_width: int = 360, max_height: int = 200) -> None:
        """加载第一张可读图片作为缩略预览（最大 360x200）。"""
        for path in paths:
            pixmap = QPixmap(path)
            if pixmap.isNull():
                continue
            scaled = pixmap.scaled(
                max_width,
                max_height,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.preview_label.setPixmap(scaled)
            self.preview_label.setFixedSize(scaled.size())
            self.preview_label.setVisible(True)
            return
        self.preview_label.setVisible(False)

    # --------------------------------------------------------- open folder ---
    def _folder_to_open(self) -> str:
        if self.result_paths:
            return str(Path(self.result_paths[0]).parent)
        if self._last_output_dir:
            return self._last_output_dir
        return self._effective_output_dir()

    def _open_output_folder(self, folder: str | None = None) -> None:
        target = folder or self._folder_to_open()
        try:
            Path(target).mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        self._log("MEDIA", f"打开输出目录：{target}")
        try:
            if sys.platform.startswith("win"):
                os.startfile(target)  # type: ignore[attr-defined]
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(target))
        except Exception as exc:
            self._set_status(f"打开文件夹失败：{exc}", error=True)

    open_output_folder = _open_output_folder

    # ------------------------------------------------------------- closing ---
    def _mark_closing(self) -> None:
        self._closing = True
        event = self.stop_event
        if event is not None:
            event.set()
        # 让仍在进行中的任务结果失效，避免关闭后回写界面。
        self._run_token += 1
        self._busy = False

    def reject(self) -> None:  # Esc / 取消按钮
        self._mark_closing()
        super().reject()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        self._mark_closing()
        super().closeEvent(event)

    def done(self, result: int) -> None:
        self._mark_closing()
        super().done(result)

    def __del__(self):  # pragma: no cover - 防御性
        event = getattr(self, "stop_event", None)
        if event is not None:
            try:
                event.set()
            except Exception:
                pass
