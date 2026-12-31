from __future__ import annotations

LANGUAGES = {"zh": "中文", "en": "English"}

_language = "zh"

TRANSLATIONS: dict[str, str] = {
    # 通用
    "确定": "OK",
    "取消": "Cancel",
    "保存": "Save",
    "关闭": "Close",
    "删除": "Delete",
    "清空": "Clear",
    "是": "Yes",
    "否": "No",
    "关于": "About",
    "设置": "Settings",
    "语言": "Language",
    "主题": "Theme",
    "字号": "Font size",
    "深色": "Dark",
    "浅色": "Light",
    "模型": "Model",
    "会话": "Sessions",
    "搜索": "Search",
    "导入": "Import",
    "导出": "Export",
    "发送": "Send",
    "停止": "Stop",
    "重试": "Retry",
    "全屏": "Fullscreen",
    # Flash 主界面
    "新建对话": "New chat",
    "新建会话": "New session",
    "导入对话": "Import chat",
    "导出对话": "Export chat",
    "打开数据目录": "Open data folder",
    "导出配置": "Export config",
    "导入配置": "Import config",
    "PY 检测": "Python check",
    "模型配置": "Model settings",
    "对话提示词": "Chat prompt",
    "导入提示词（.md/.json/…）": "Import prompt (.md/.json/…)",
    "导出提示词 (.md)": "Export prompt (.md)",
    "从文件导入": "Import from file",
    "导出 (.md)": "Export (.md)",
    "取消编辑": "Cancel edit",
    "还没有对话。": "No conversations yet.",
    "开始新的对话": "Start a new chat",
    "设置": "Settings",
    "服务": "Service",
    "生成参数": "Generation",
    "显示": "Display",
    "数据": "Data",
    "配置档案": "Profiles",
    "接口地址": "Base URL",
    "API Key": "API Key",
    "最大 tokens": "Max tokens",
    "温度": "Temperature",
    "思考强度": "Thinking effort",
    "超时（秒）": "Timeout (s)",
    "系统提示词": "System prompt",
    "保存设置": "Save settings",
    "测试连接": "Test connection",
    "拉取列表": "Fetch models",
    "服务预设": "Provider preset",
    "新建": "New",
    "载入": "Load",
    "另存为": "Save as",
    "在对话里显示思考内容": "Show thinking in chat",
    "启动时打开 Agent Next 控制台": "Open Agent Next console on start",
    "现在打开": "Open now",
    "重启后生效": "Takes effect after restart",
    "制作人：Exusiai256": "Made by Exusiai256",
    "使用 DeepSeek Harness": "Built with DeepSeek Harness",
    "花费 75.8CNY 制作": "Cost 75.8 CNY to build",
    "开源协议：AGPL-3.0": "License: AGPL-3.0",
    "可自由使用、修改、分发（包括商用）；衍生作品需同样以 AGPL-3.0 开源": "Free to use, modify and distribute (including commercially); derivatives must also be open source under AGPL-3.0",
    "自动允许所有工具调用（不推荐，除非你完全信任当前模型）": "Allow all tool calls automatically (not recommended; only for models you fully trust)",
    "默认每次调用工具都先弹框问你。自动允许等于放弃这道确认，只建议在临时机器或完全可信的模型上使用。": "By default every tool call asks first. Auto-allow gives up that confirmation; only use it on a throwaway machine or with a model you fully trust.",
    "已取消：仍保持「每次工具调用都先弹框问你」。": "Cancelled: every tool call will still ask first.",
    "自动允许所有工具调用 · 二次确认": "Auto-allow all tool calls · Confirm",
    "开启后模型调用工具不会再逐次弹框确认；效率高，但模型写错、删错文件时来不及拦。开启前会再确认一次。": "When on, tool calls run without asking each time; faster, but a wrong or destructive action cannot be stopped in time. You will be asked once more before enabling.",
    # 标点 / 状态
    "就绪": "Ready",
    "正在停止…": "Stopping…",
    "设置已保存": "Settings saved",
    "对话提示词已保存": "Chat prompt saved",
    "已复制": "Copied",
    "已删除": "Deleted",
    "已停止": "Stopped",
    # Pro 主界面
    "＋ 新建对话": "+ New chat",
    "搜索消息…": "Search messages…",
    "工具箱": "Toolbox",
    "用量统计": "Usage",
    "聊天记录编辑器": "Chat file editor",
    "重新生成": "Regenerate",
    "复制回复": "Copy reply",
    "编辑上一条": "Edit last message",
    "删除最后一轮": "Delete last turn",
    "分叉": "Fork",
    "附件": "Attach",
    "输入消息，Enter 发送，Shift+Enter 换行": "Type a message. Enter to send, Shift+Enter for newline",
    "依赖未安装": "Dependencies missing",
    "连接": "Connection",
    "外观": "Appearance",
    "上下文上限 tokens": "Context limit (tokens)",
    "Off 时向接口声明 enable_thinking=false（仅部分接口支持）": "Send enable_thinking=false on Off (only some endpoints)",
    "流式输出": "Stream output",
    "从 Flash 导入": "Import from Flash",
    "运行 PY 检测": "Run Python check",
    "从 Kelivo / Rikka 导入提示词": "Import prompt from file",
    "导入提示词（.md/.json/…）": "Import prompt (.md/.json/…)",
    "导出提示词 (.md)": "Export prompt (.md)",
    "Agent Next 命令": "Agent Next commands",
    # 编辑器 / 工具
    "聊天记录编辑器": "Chat file editor",
    "打开文件": "Open file",
    "保存": "Save",
    "另存为": "Save as",
    "读取当前对话": "Load current chat",
    "保存到数据库": "Save to database",
    "新增块": "Add block",
    "添加": "Add",
    "固定": "Fixed",
    "系统级": "System",
    "不可编辑": "Read-only",
    "删除块": "Delete block",
    "工具": "Tool",
    "执行": "Run",
    "输入内容": "Input",
    "结果": "Result",
    "选一个工具，输入后点执行": "Pick a tool, enter text, then Run",
    "工具分类": "Categories",
    "全部": "All",
    "Pro 功能": "Pro features",
    "文本与数据": "Text & data",
    "编码与解析": "Encoding & parsing",
    "哈希与生成": "Hash & generate",
    "图片与酒馆": "Images & Tavern",
    # 工具箱：每个工具的一句话说明与输入提示
    "把压缩成一行的 JSON 展开成带缩进、方便阅读的格式。": "Expand single-line JSON into an indented, readable layout.",
    "去掉空白和换行，把 JSON 压成一行，省空间也省 Token。": "Strip whitespace and newlines to minify JSON into one line.",
    "把一个对象数组转成 CSV 表格文本（第一行是表头）。": "Convert an array of objects into CSV text (first row is the header).",
    "把 CSV 文本（第一行是表头）转成对象数组形式的 JSON。": "Convert CSV text (first row is the header) into an array of JSON objects.",
    "统计字符数、行数、词块数，并粗估 Token 数。": "Count characters, lines and chunks, and roughly estimate tokens.",
    "粗估这段文字大约占多少 Token（不是计费值）。": "Roughly estimate how many tokens this text takes (not a billing figure).",
    "把文本按 UTF-8 编码成 Base64 字符串。": "Encode text as a Base64 string using UTF-8.",
    "把 Base64 字符串还原成文本，无法解码的字节会替换掉。": "Decode a Base64 string back to text; undecodable bytes are replaced.",
    "对 URL 里的保留字符做百分号编码，适合拼查询参数。": "Percent-encode reserved URL characters — handy for query parameters.",
    "把百分号编码还原成可读文本。": "Turn percent-encoded text back into readable text.",
    "把 < > & 引号等转成 HTML 实体，防止标签被当成代码。": "Escape < > & quotes as HTML entities so tags are not treated as code.",
    "把 HTML 实体还原成正常字符。": "Turn HTML entities back into normal characters.",
    "拆出 scheme、host、path、query、fragment 几个部分。": "Split out scheme, host, path, query and fragment.",
    "解码 JWT 的 header 和 payload（只解码，不校验签名）。": "Decode a JWT header and payload (decode only, no signature check).",
    "计算文本的 MD5 摘要（32 位十六进制）。": "Compute the MD5 digest of the text (32 hex chars).",
    "计算文本的 SHA-256 摘要（64 位十六进制）。": "Compute the SHA-256 digest of the text (64 hex chars).",
    "生成一个随机的 UUID v4，不需要输入内容。": "Generate a random UUID v4 — no input needed.",
    "生成 24 位随机密码，大小写字母、数字和符号混合。": "Generate a 24-character password with letters, digits and symbols.",
    "输入秒级或毫秒级时间戳，输出本地时区的 ISO 日期时间。": "Enter a second or millisecond timestamp, get a local ISO date-time.",
    "输入 ISO 日期时间（如 2025-01-01 08:00:00），输出秒级时间戳。": "Enter an ISO date-time (e.g. 2025-01-01 08:00:00), get a second timestamp.",
    "粘贴图片路径、Base64 或 data:image/... 文本，输出图片 JSON。": "Paste an image path, Base64 or data:image/... text to get image JSON.",
    "粘贴 SillyTavern 角色卡 JSON，提取成 Markdown 文本。": "Paste a SillyTavern character card JSON to extract Markdown text.",
    "粘贴酒馆聊天 JSON 或 JSONL，提取成可读的对话记录。": "Paste SillyTavern chat JSON or JSONL to extract a readable transcript.",
    "粘贴 JSON，例如 {\"name\":\"Agent Next\",\"ok\":true}": "Paste JSON, e.g. {\"name\":\"Agent Next\",\"ok\":true}",
    "粘贴 JSON，例如 { \"name\": \"Agent Next\", \"ok\": true }": "Paste JSON, e.g. { \"name\": \"Agent Next\", \"ok\": true }",
    "粘贴对象数组，例如 [{\"name\":\"小明\",\"age\":18},{\"name\":\"小红\",\"age\":17}]": "Paste an array of objects, e.g. [{\"name\":\"Ming\",\"age\":18},{\"name\":\"Hong\",\"age\":17}]",
    "粘贴 CSV，第一行是表头：\nname,age\n小明,18\n小红,17": "Paste CSV with a header row:\nname,age\nMing,18\nHong,17",
    "粘贴或输入要统计的文本": "Paste or type text to count",
    "粘贴要估算 Token 的文字": "Paste text to estimate tokens",
    "输入要编码的文本，例如 hello world": "Text to encode, e.g. hello world",
    "粘贴 Base64，例如 QWdlbnQgTmV4dCBQcm8g5bel5YW3566x": "Paste Base64, e.g. QWdlbnQgTmV4dCBQcm8g5bel5YW3566x",
    "输入要编码的文字或链接": "Text or link to encode",
    "粘贴含 %XX 的文本，例如 https%3A%2F%2Ffucu.be": "Paste %XX text, e.g. https%3A%2F%2Ffucu.be",
    "输入含标签的文本，例如 <b>hello</b> & \"hi\"": "Text with tags, e.g. <b>hello</b> & \"hi\"",
    "粘贴 HTML 实体，例如 &lt;b&gt;hello&lt;/b&gt;": "Paste HTML entities, e.g. &lt;b&gt;hello&lt;/b&gt;",
    "粘贴完整链接，例如 https://example.com/path?a=1#top": "Paste a full URL, e.g. https://example.com/path?a=1#top",
    "粘贴 JWT（三段用点分隔），只解码不看签名": "Paste a JWT (three dot-separated parts); decoded only",
    "输入要计算 MD5 的文本": "Text to hash with MD5",
    "输入要计算 SHA-256 的文本": "Text to hash with SHA-256",
    "不需要输入，直接点「执行」": "No input needed — just press Run",
    "输入时间戳，例如 1735689600 或 1735689600000": "Enter a timestamp, e.g. 1735689600 or 1735689600000",
    "例如 2025-01-01 08:00:00 或 2025-01-01T08:00:00+08:00": "e.g. 2025-01-01 08:00:00 or 2025-01-01T08:00:00+08:00",
    "粘贴图片路径、Base64 或 data:image/... 文本（不是文件选择框）": "Paste an image path, Base64 or data:image/... text (not a file picker)",
    "粘贴角色卡 JSON，例如 {\"name\":\"爱丽丝\",\"description\":\"可靠的助手\"}": "Paste card JSON, e.g. {\"name\":\"Alice\",\"description\":\"A reliable assistant\"}",
    "粘贴酒馆聊天 JSON 或 JSONL，例如 {\"messages\":[{\"name\":\"小明\",\"mes\":\"你好\"}]}": "Paste chat JSON or JSONL, e.g. {\"messages\":[{\"name\":\"Ming\",\"mes\":\"Hi\"}]}",
    "复制结果": "Copy result",
    "交换": "Swap",
    "把结果放回输入框，方便接着解码 / 反向转换": "Put the result back into the input to decode or convert back",
    "还没有结果": "No result yet",
    "已复制结果": "Result copied",
    "已把结果放回输入框": "Result moved to the input",
    "已清空": "Cleared",
    "完成": "Done",
    "执行失败": "Failed",
    "从下面选一个打开，工具箱会先让位。": "Pick one below; the toolbox steps aside.",
    "选一个 Pro 功能打开": "Pick a Pro feature to open",
    "这个工具不需要输入，直接点「执行」": "No input needed — just press Run",
    # 工具箱改版
    "输入": "Input",
    "小工具": "Tools",
    "填入示例": "Fill example",
    "把当前工具的示例填进输入框，再点「执行」": "Put the current tool's example into the input, then press Run",
    "输入后点执行": "Enter, then Run",
    "直接点执行": "Just press Run",
    "已填入示例": "Example filled",
    "用结果再算一次": "Reuse result",
    "整理、转换、统计文本和 JSON": "Clean up, convert and count text and JSON",
    "Base64、URL、HTML、JWT 互转与拆解": "Base64, URL, HTML and JWT conversion",
    "摘要、随机串和时间戳": "Hashes, random strings and timestamps",
    "图片 JSON 与 SillyTavern 数据": "Image JSON and SillyTavern data",
    # 更多界面
    "模型": "Model",
    "全屏": "Fullscreen",
    "导入": "Import",
    "转换": "Convert",
    "导出": "Export",
    "记录": "Log",
    "＋  新建对话": "+  New chat",
    "自动存到 data/sessions\n右键重命名 / 删除": "Saved to data/sessions\nRight-click to rename / delete",
    "新会话": "New session",
    "Enter 发送 · Shift+Enter 换行": "Enter to send · Shift+Enter for newline",
    "还没有对话。": "No conversations yet.",
    "在下面打一句话开始；也可以从右上角导入一份旧记录。": "Type below to start, or import an old record from the top right.",
    "接口、模型和单次回复上限都在「设置」里；聊天历史默认全部发送。": "Endpoint, model and limits live in Settings; full history is sent by default.",
    "开始新的对话": "Start a new chat",
    "在下面输入第一句话。Enter 发送，Shift + Enter 换行。": "Type your first message. Enter to send, Shift+Enter for newline.",
    "想翻旧记录的话，右上角有「导入」。": "To browse old records, use Import at the top right.",
    # Pro
    "多标签 · SQLite · 附件": "Tabs · SQLite · Attachments",
    "搜索消息…": "Search messages…",
    "用量统计": "Usage stats",
    "导入对话": "Import chat",
    "工具箱": "Toolbox",
    "SQLite 数据库": "SQLite database",
    "Pro 版独立存储，不会动 Flash 的 data/。": "Pro stores separately and never touches Flash's data/.",
    "运行 PY 检测": "Run Python check",
    "保存后立即生效": "Applies immediately",
    "服务预设": "Provider preset",
    "名称": "Name",
    "显示": "Show",
    "拉取列表": "Fetch list",
    "上下文上限 tokens": "Context limit (tokens)",
    "流式输出": "Stream output",
    "Max tokens": "Max tokens",
    "Temperature": "Temperature",
    "Top P": "Top P",
    "删除": "Delete",
    "新建": "New",
    "错误重试": "Error retry",
    "自动重试": "Auto retry",
    "次数": "Attempts",
    "间隔（秒）": "Delay (s)",
    "只重试还没拿到正文前的断线、限流和 5xx；已经收到内容不重来": "Retries disconnects, rate limits and 5xx only before any text arrives; content already received is never replayed",
    "请求失败": "Request failed",
    "请求没有完成，下面保留服务端/网络原话。": "The request did not complete. The server/network message is shown below.",
    # HARNESS
    "HARNESS": "HARNESS",
    "启用 HARNESS（在对话页底部也可以随时开关）": "Enable HARNESS (can also be toggled at the bottom of the chat)",
    "对话工具": "Chat tools",
    "让模型调用：run_shell（PowerShell）、read_file、write_file、list_dir。每次调用工具前都会先弹框问你。": "Lets the model call run_shell (PowerShell), read_file, write_file and list_dir. You are asked for approval before every call.",
    "工作目录": "Workspace",
    "选择目录": "Choose folder",
    "写文件、列目录的默认位置；运行命令不指定 cwd 时也在这里。留空则用用户目录下的 AgentNextHarness。": "Default location for writing and listing files; shell commands without cwd run here too. Leave empty to use AgentNextHarness under your home folder.",
    "最大轮数": "Max rounds",
    "审批": "Approval",
    "管理员权限": "Administrator",
    "当前已是管理员权限": "Running as administrator",
    "当前是普通权限（需要管理员权限的操作会提示用管理员身份打开 run-pro-admin.bat）": "Running as a standard user (operations that need administrator rights will ask you to open run-pro-admin.bat as administrator)",
    "该功能需要管理员权限，请使用管理员权限打开.bat文件": "This feature requires administrator rights. Please run the .bat file as administrator.",
    "需要管理员权限": "Administrator rights required",
    "允许": "Allow",
    "拒绝": "Deny",
    "HARNESS · 允许执行工具？": "HARNESS · Allow this tool call?",
    "附件读取失败": "Failed to read attachment",
    "工具结果": "Tool result",
    "已停止": "Stopped",
    "完成": "Done",
    "正在生成…": "Generating…",
    # 主题 / 工作区 / 彩蛋
    "主题": "Theme",
    "自定义配色": "Custom colors",
    "深色（默认）": "Dark (default)",
    "经典": "Classic",
    "粉色": "Pink",
    "浅蓝": "Sky blue",
    "浅色": "Light",
    "打开调色盘…": "Open color picker…",
    "工作区": "Workspace",
    "工作区权限": "Workspace access",
    "可读全盘 · 只写工作区": "Read anywhere · write in workspace",
    "只读全盘": "Read anywhere only",
    "全部访问权限": "Full access",
    "可以读取、列出这台电脑上的任意目录，也可以运行只读命令；但写文件、改文件只能在 HARNESS 工作区里，命令里明显的写入操作也只能落在工作区内。": "Can read and list any folder on this computer and run read-only commands; writing or modifying files is limited to the HARNESS workspace, and shell commands that clearly write may only target the workspace.",
    "可以读取、列出这台电脑上的任意文件；不能写文件，也不能运行命令。": "Can read and list any file on this computer; cannot write files or run commands.",
    "模型可以读写这台电脑上的任意位置、运行任意命令（受保护的系统目录仍需要管理员权限）。开启前需要二次确认。": "The model may read and write anywhere on this computer and run any command (protected system folders still need administrator rights). Requires a second confirmation to enable.",
    "只读模式可以读取任意文件，但不能写；要": "Read-only mode can read any file but cannot write; to ",
    "工作区默认是程序目录下的 workspace 文件夹（exe 版在 exe 旁边）。留空就用这个默认位置；对话页底部勾上 HARNESS 之后，就可以选择工作区权限。": "The workspace defaults to the workspace folder next to the program (next to the exe in the packaged build). Leave empty to use it; tick HARNESS at the bottom of the chat to choose workspace access.",
    "深色是原来的默认配色；经典 / 粉色 / 浅蓝是另外调好的几套，保存后立即生效。选「自定义配色」可以用调色盘挑背景、面板、文字和强调色。": "Dark is the original default. Classic, Pink and Sky blue are ready-made alternatives and apply on save. Pick Custom colors to choose background, panel, text and accent with the color picker.",
    "开发者的话": "A note from the developer",
    "保存后立即生效": "Applied immediately after saving",
    "协议风格": "Protocol style",
    "OpenAI 兼容（DeepSeek / 中转站 / 本地模型）": "OpenAI compatible (DeepSeek / relays / local models)",
    "Claude（Anthropic Messages）": "Claude (Anthropic Messages)",
    "xAI（Grok）": "xAI (Grok)",
    "走 /chat/completions，DeepSeek、多数中转站和本地模型都选这个。": "Uses /chat/completions — pick this for DeepSeek, most relays and local models.",
    "走 /v1/messages，使用 x-api-key 和 anthropic-version；模型名如 claude-sonnet-4-5。": "Uses /v1/messages with x-api-key and anthropic-version; model names look like claude-sonnet-4-5.",
    "走 /v1/chat/completions，使用 Authorization: Bearer；官方地址可只填 https://api.x.ai。": "Uses /v1/chat/completions with Authorization: Bearer; the official base can be just https://api.x.ai.",
    "赞助商": "Sponsors",
    "感谢 FuCube 提供 API 支持": "Thanks to FuCube for API support",
    "媒体生成": "Media generation",
    "＋ 新分支": "+ New branch",
    "打开 fucu.be": "Open fucu.be",
    "编辑中，发送后会新建一个分支（原消息保留）": "Editing — sending creates a new branch (the original stays)",
    "正在生成新分支…": "Generating a new branch…",
    "已切换分支": "Switched branch",
    "当前分支": "Current branch",
    "切换到这个分支": "Switch to this branch",
    "正在生成，稍后再切换分支": "Generating — switch branches in a moment",
    "已保存": "Saved",
    "关闭": "Close",
}


def set_language(code: str) -> None:
    global _language
    _language = "en" if str(code).lower().startswith("en") else "zh"


def get_language() -> str:
    return _language


def t(text: str) -> str:
    if _language != "en":
        return text
    return TRANSLATIONS.get(text, text)


def _translate_text_widget(widget) -> None:
    try:
        current = widget.cget("text")
    except Exception:
        return
    if not isinstance(current, str):
        return
    source = getattr(widget, "_i18n_src", None)
    if source is None:
        widget._i18n_src = current
        source = current
    try:
        widget.configure(text=t(source))
    except Exception:
        pass


def translate_tk_tree(widget) -> None:
    for child in widget.winfo_children():
        _translate_text_widget(child)
        translate_tk_tree(child)


def translate_notebook(notebook) -> None:
    sources = getattr(notebook, "_i18n_tabs", None)
    if sources is None:
        sources = [notebook.tab(i, "text") for i in range(notebook.index("end"))]
        notebook._i18n_tabs = sources
    for index, source in enumerate(sources):
        notebook.tab(index, text=t(source))


def translate_qt_tree(root) -> None:
    from PySide6.QtWidgets import (
        QAbstractButton,
        QComboBox,
        QGroupBox,
        QLabel,
        QLineEdit,
        QListWidget,
        QTabWidget,
        QWidget,
    )

    widgets = list(root.findChildren(QWidget)) if hasattr(root, "findChildren") else []
    if isinstance(root, QWidget):
        widgets.append(root)
    for widget in widgets:
        try:
            if isinstance(widget, QTabWidget):
                sources = getattr(widget, "_i18n_tabs", None)
                if sources is None:
                    sources = [widget.tabText(i) for i in range(widget.count())]
                    widget._i18n_tabs = sources
                for index, source in enumerate(sources[: widget.count()]):
                    widget.setTabText(index, t(source))
            elif isinstance(widget, (QLabel, QAbstractButton, QGroupBox)):
                source = getattr(widget, "_i18n_src", None)
                current = widget.text()
                if source is None:
                    widget._i18n_src = current
                    source = current
                widget.setText(t(source))
            elif isinstance(widget, QComboBox):
                sources = getattr(widget, "_i18n_items", None)
                if sources is None:
                    sources = [widget.itemText(i) for i in range(widget.count())]
                    widget._i18n_items = sources
                for index, source in enumerate(sources[: widget.count()]):
                    widget.setItemText(index, t(source))
            elif isinstance(widget, QLineEdit):
                source = getattr(widget, "_i18n_ph", None)
                current = widget.placeholderText()
                if source is None:
                    widget._i18n_ph = current
                    source = current
                widget.setPlaceholderText(t(source))
            elif isinstance(widget, QListWidget):
                sources = getattr(widget, "_i18n_rows", None)
                if sources is None:
                    sources = [widget.item(i).text() for i in range(widget.count())]
                    widget._i18n_rows = sources
                for index, source in enumerate(sources[: widget.count()]):
                    widget.item(index).setText(t(source))
        except Exception:
            continue
