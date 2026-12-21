# Freefall Console for Windows

一个本地可视化配置面板，让 Windows 用户不必手写 TOML、不必记 `vendor:model` 格式、也不必在多个终端窗口之间切换。它只调用上游已有的能力，不改动大脑与安全门。

## 快速开始

双击 `tools\启动控制台.cmd`，或者：

```bat
uv venv .venv
uv pip install -p .venv\Scripts\python.exe -e .
.venv\Scripts\python.exe tools\freefall_console.py
```

浏览器会自动打开 `http://127.0.0.1:8767/`。控制台只监听回环地址，按 Ctrl+C 或关闭窗口即可停止。

可选创建开始菜单/桌面快捷方式（无需管理员权限）：

```powershell
powershell -ExecutionPolicy Bypass -File tools\install-console.ps1
```

自检：`python tools\smoke_test.py`（50 项检查，纯标准库，无需 pytest 或上游依赖）。

## 界面设计（1.2.0 起重构）

按 Material 3 / Apple HIG / Fluent Design 建立统一设计系统：Fluent 靛蓝色板、完整深浅色 token、8pt 间距网格、44px 最小触控尺寸、清晰焦点环、hover / active / disabled / loading 状态与交错淡入动效。

左侧导航把功能分为 4 个聚焦视图，避免长页面滚动：

| 视图 | 内容 |
|---|---|
| **快速开始** | 默认首屏，三步向导（见下） |
| **模型与密钥** | 模型槽位、公开模型目录、**自定义接口地址**、会话 API Key、配置保存 |
| **运行与日志** | `--private` 应用选择、本地大脑控制、dry-run / live 任务与实时日志 |
| **诊断中心** | `doctor`、`doctor --ping`、`replay`、版本与依赖诊断 |

顶部可切换深浅色主题（自动跟随系统并记住选择），也可「一键推荐配置」。

## 3 步上手（新手默认界面）

参考 Claude Desktop / Cursor / LM Studio 的首次启动体验，打开页面默认看到的是**三步向导**，不是一堆参数：

1. **选择服务 / 订阅**：9 张大卡片，除 OpenRouter / OpenAI / Anthropic / Gemini / Ollama / Demo 外，新增 **DeepSeek 订阅**、**OpenCode 订阅（Zen / Inference）**、**自定义 URL + API Key**，每张卡写明适用人群、费用与隐私。
2. **填 URL、模型与密钥**：按所选方案只显示需要的输入框——接口地址 Base URL、模型 ID、API Key（可显示/隐藏），OpenCode 额外提供 Zen / Inference 切换；附协议说明与「测试连接」按钮。测试时 URL 与密钥只进本进程内存，不提前写盘。
3. **确认并启动**：表格化摘要展示最终 `provider:model`、接口地址、安全检查与密钥去向，一键应用并启动大脑；完成后可直接「试一个安全示例任务」（dry-run）。

### 两个订阅怎么填

- **DeepSeek**：默认模型 `deepseek-flash`（上游原生支持视觉），接口地址留空即用 `https://api.deepseek.com`，密钥填 DeepSeek 平台的 API Key，对应 `DEEPSEEK_API_KEY`。
- **OpenCode Zen / Inference**：选择接入方式（默认 Zen `https://opencode.ai/zen/v1`，GPT 系列走 `/responses`），模型 ID 填你在 OpenCode 控制台确认过的 ID（例如 `gpt-5.5`，不要带 `opencode/` 前缀），密钥填 OpenCode 的 API Key，对应 `OPENAI_API_KEY`。要用 `/chat/completions` 的开源模型时，选「自定义 URL」方案并填对应地址。
- **自定义服务**：填任意 OpenAI 兼容 `/chat/completions` 地址（自建 vLLM / LM Studio / 中转网关 / 其他订阅）、模型 ID 和 API Key，对应 `OPENAI_COMPATIBLE_API_KEY`。非本机 `http://` 地址会被拒绝（防止密钥与画面明文传输），请使用 `https://`。

**重要**：通过本控制台启动大脑时，API Key 只需在页面里输入（内存注入）。如果以后**直接双击 Windows 客户端**（不经控制台），则需在 Windows「用户环境变量」里设置对应的 `DEEPSEEK_API_KEY` / `OPENAI_API_KEY` / `OPENAI_COMPATIBLE_API_KEY`；自定义接口地址已经保存在 `%APPDATA%\Freefall\config.toml` 的 `[base_urls]` 表，会自动生效。

## 能做什么

| 区域 | 能力 | 复用的上游实现 |
|---|---|---|
| 自定义接口 | 按服务类型查看、保存、恢复默认 `base_url`；行级更新 `[base_urls]` 表，保留注释与其他表；显示当前被覆盖的地址 | `config.DEFAULT_BASE_URLS`、`config.check_base_url`、`FREEFALL_<VENDOR>_BASE_URL` |
| 模型与密钥 | 从公开目录加载模型，显示成功率/安全性标记，支持搜索与排序，单模型连通性测试；选择 planner、decider、STT；密钥只在进程内存中 | `freefall models --json`、`model_picks.json`、`config.DEFAULT_KEY_ENVS` |
| 配置保存 | 顶层行级写入 `%APPDATA%\Freefall\config.toml`，保留原有表、注释与格式，原子替换并留 `.bak`；白名单字段与校验，不写密钥 | `freefall.config` 的加载顺序与安全约束 |
| 应用选择 | 列出运行中的 `.exe`，点击选择 `--private` 绑定目标；提示被客户端拒绝的外壳应用 | Windows 客户端的 `--private` 语义 |
| 大脑与运行 | 启动/停止本地 brain，输入任务，dry-run 或 live，实时查看输出 | `freefall serve`、`freefall-windows` / `freefall run` |
| 健康检查 | 直接运行 doctor（可选 ping）与 replay | `freefall doctor`、`freefall replay` |

## Windows 配置路径

上游原本只读 `~/.config/freefall/config.toml` 和工作目录的 `freefall.toml`。本改造在 Windows 上把 `%APPDATA%\Freefall\config.toml` 加入并且放在最高优先级，旧路径继续作为回退；工作目录文件仍最后加载且保持不可信限制（不能指定模型、端点或削弱安全检查）。

## 安全边界

- **密钥不落盘**：页面里输入的密钥只存在控制台进程内存中，启动子进程时通过环境变量注入；导出的 `.env` 模板只有变量名，没有值。
- **接口地址校验**：沿用上游 `check_base_url` 规则——仅 http/https、URL 中不允许账号密码、非本机 http 一律拒绝（除非显式设置 `FREEFALL_ALLOW_CLEARTEXT_BASE_URL=1`）。
- **不执行任意命令**：子进程命令是固定白名单，参数由页面显式提供。
- **写操作需要 CSRF token**；服务只绑定 `127.0.0.1`，并校验 `Host` / `Origin` 以防 DNS rebinding 与跨站请求。
- **严格 CSP**：`script-src 'self'`，前端 JS 为独立文件，无内联脚本；拒绝被嵌入 iframe；零外部字体/CDN 请求，完全离线可用。
- **配置白名单与范围校验**：`confirmations`、`risk_check`、`codex_bin`、`keys` 等安全敏感字段不能通过顶层配置接口修改；`[base_urls]` 通过专用接口按厂商白名单更新；数值、模型格式与 `--private` 名称均做校验；同时只允许一个活跃任务。
- **审计不敏感**：内存审计只记录方法、路径与状态码，不记录密钥或任务文本。详见 [SECURITY-CONSOLE.md](../SECURITY-CONSOLE.md)。
- dry-run 是默认模式；live 模式仍遵循上游的确认与安全门。

## 已知限制

- 本机没有安装上游依赖时，`doctor` / `models` 仍能显示上游的报错文本；模型列表会回退到内置的 `model_picks.json`；但向导、密钥管理与自定义地址设置都可以正常使用。
- 控制台不提供 push-to-talk 麦克风采集；语音输入请使用上游 CLI/app。
- Windows MSI 尚未签名；客户端的 drive 模式仍被上游客户端拒绝（其 README 中的 TODO）。
