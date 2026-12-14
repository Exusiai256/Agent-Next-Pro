# Agent Next Pro

> 整码已经过人工复查 放心使用

Agent Next 的 Pro 版，给正常或者稍微好一点的电脑用。跟 Flash 完全是两套东西，代码不共用，数据也不共用，装在一起互不影响。

![Pro 主界面](screenshot-pro.png)

|  | Flash | Pro |
| --- | --- | --- |
| 界面 | Tkinter | PySide6 / Qt |
| 会话 | 单窗口切换 | 多标签 |
| 存储 | JSON 文件 | SQLite |
| 网络 | urllib | httpx |
| 附件 | 没有 | 图片和文本文件 |
| 日志 | 外挂 PowerShell | 内置面板 + 可选控制台 |

Flash 那边讲究的是轻，双击就能跑。Pro 这边功能多，启动也慢一点，第一次用要先装依赖。

## 装依赖和启动

依赖装在项目自己的 `.venv` 里，不碰系统 Python，也不碰 Flash：

```text
PySide6-Essentials 6.12.0
httpx 0.29.0
markdown 3.11.4
```

本机已经装好了，直接双击 `run-pro.bat` 就能开。想连控制台一起开就双击 `run-pro-console.bat`，它会额外拉一个 `Agent Next Pro Console` 窗口跟日志。

第一次打开会先弹 OOBE：选语言、选字号、检测 Python。缺依赖的话，OOBE 里点「安装 / 修复依赖」，它会调用 `_boot/setup_env.py` 建虚拟环境并装 `requirements.txt`，不用再找 `setup-pro.bat`。

`run-pro.bat` 实际调用的是 `_boot/run.py`，入口脚本收在 `_boot/` 里，免得误删。

命令行启动也行：

```bat
.venv\Scripts\python.exe app.py
```

第一次打开会建一个空的 `DeepSeek` 档案，去设置里填地址、Key、模型。设置里内置了 DeepSeek、OpenAI、Ollama、LM Studio 几个预设，点一下把地址和模型带进来，再改自己的。

## 和 Flash 不一样的地方

多标签算是 Pro 最直接的区别。几个会话可以同时开着，切换标签的时候流式输出不会串，正在生成的那个标签自己继续跑。

消息可以带附件。图片会转成 base64 data URL 发给模型；Word、Excel、PowerPoint（`.docx`、`.xlsx`、`.pptx`）会把里面的文字抽出来再发，不把整个压缩包塞给模型；纯文本文件直接进上下文；其他二进制文件也按 base64 附上，文件大了请求体会跟着大，自己注意一下。

图片大了请求体同样会跟着大，发之前自己压一下。

搜索是跨会话的，正文和思考内容都搜，结果里带会话名。Pro 的搜索走的是 LIKE，因为实测中文两字词在 FTS 里召回太差；旧库里的 FTS 表启动时会清掉。

界面上有个内置的开发控制台，`Ctrl + \`` 打开，能看到 HTTP 请求、原始 SSE 和错误，不用另开窗口。要完整的原文日志，就用 `run-pro-console.bat` 启动，日志在 `data/logs/`。

配置档案可以存多套，接口、Key、模型、参数一起存，侧边栏下拉直接切。Key 在 Windows 下用当前用户的 DPAPI 加密，拷到别的账户解不开。

工具箱里有 JSON 格式化、JSON 和 CSV 互转、Base64、URL、HTML、时间戳、MD5、SHA-256、Token 估算、UUID、随机密码、JWT 解码、文本统计，还有两个酒馆 JSON 的离线提取。都是本地算，不联网。

## 聊天记录编辑器

在工具箱里。打开时会先看到一句提示：

> 如果不是必须需要或聊天记录出现问题请勿使用

因为这东西是修文件用的，平时用不上。按块编辑，`Start`、`End`、轮次号这三样是固定的，改不了也删不了；`title`、`Prompt`、`user`、`AIthinking`、`AImaintext` 这些可以改。`system` 和 `error` 属于系统级，只读，不会变成对话消息。

除了改 `.ant` 文件，也能直接读当前打开的 SQLite 会话，改完写回数据库。保存一律写 UTF-8 无 BOM。

## 提示词和中英文

设置里的系统提示词、对话页的「对话提示词」，都能导入 `.md`、`.markdown`、`.txt`、`.json`、`.yaml`、`.yml`、`.zip`。Markdown 排在第一个，因为这本来就是给你自己写、自己改的。也能把当前提示词导出成 `.md`。

对话提示词填了会盖掉全局的，留空就用全局的。它作为 system 消息发出去，不会混进历史记录，导出的文件里是单独的 `Prompt` 块。

语言在设置 → 外观里切中文 / English，保存后立刻生效，不用重启。

## 思考强度

`off / low / medium / high / max`。

不选 off 的时候会发 `reasoning_effort`，思考内容在正文前面单独显示，生成过程中和正文也是分开的两块，不会粘成一坨。

选 off 的时候默认什么都不发，服务端要是硬回思考内容，客户端会丢掉，不显示也不存盘。有些接口认 `enable_thinking` 这个字段，想主动声明关闭的话设置里有个勾，默认不勾，因为不是每个中转都吃它。

上下文也有限额，默认 160000 tokens，超了从最旧的整轮开始裁，至少留最后一轮。不是每个接口都吃得住几十万 token 的请求。

## 数据在哪

```text
agent-next-pro/
├─ data/
│  ├─ agent_next_pro.db   SQLite 数据库
│  └─ logs/               控制台日志、崩溃日志
├─ .venv/                 依赖，不上传
├─ app.py
├─ run-pro.bat
├─ run-pro-console.bat
├─ setup-pro.bat
├─ pro/
│  ├─ api.py              httpx 流式请求
│  ├─ db.py               SQLite
│  ├─ i18n.py             中英文
│  ├─ prompt_import.py    提示词文件
│  ├─ secrets.py          DPAPI
│  ├─ transcript.py       .ant / .json / Markdown
│  ├─ tavern.py           酒馆 JSON
│  └─ ui/
└─ tests/
```

Pro 不会碰 Flash 的 `data/`。

## 快捷键

| 键 | 作用 |
| --- | --- |
| `Enter` | 发送 |
| `Shift + Enter` | 换行 |
| `Ctrl + N` | 新建对话 |
| `Ctrl + F` | 搜索所有消息 |
| `Ctrl + K` | 命令面板 |
| `Ctrl + O` | 导入对话 |
| `Ctrl + Shift + E` | 导出当前对话 |
| `Ctrl + T` | 工具箱 |
| `Ctrl + ,` | 设置 |
| `` Ctrl + ` `` | 开发控制台 |

## 测试

```bat
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

测的是 SQLite 会话和搜索、DPAPI、`.ant` 往返、Markdown 导出、附件 payload、提示词文件解析、中英文和上下文裁剪。GUI 的增量和编辑器那块另有小测试，不依赖你的数据库。

## 已知的毛病

图片是原样 base64 发出去的，大图会让请求体很胖。

搜索用 LIKE 换召回，消息特别多的时候会慢一点，但不会漏中文短词。

超长会话（一千多条）第一次打开要整段渲染一次，会卡几秒；之后每轮收发是增量追加，不再整段重建。

开发控制台只留内存里的日志，关掉就没了；要留档用 `run-pro-console.bat`。

单开第二个实例会提示一句然后退出。

## 制作信息

- 制作人：Exusiai
- 使用 DeepSeek Harness
- 花费 75.8CNY 制作
- 严禁商用

