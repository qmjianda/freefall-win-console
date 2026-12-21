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

自检：`python tools\smoke_test.py`（38 项检查，纯标准库，无需 pytest 或上游依赖）。

## 3 步上手（新手默认界面，1.1.0 起）

参考 Claude Desktop / Cursor / LM Studio 的首次启动体验，打开页面默认看到的是**三步向导**，不是一堆参数：

1. **选使用方式**：6 张大卡片，用大白话说明「最省事（推荐，一个 OpenRouter 密钥）」「已有 OpenAI / Anthropic / Gemini 账号」「完全本机运行（Ollama）」「先试试界面（Demo，零门槛）」，并写清隐私与费用。
2. **填密钥 / 检查环境**：只显示当前方案需要的一个输入框，附带申请密钥链接、「测试连接」按钮和"密钥只在本进程内存、不写硬盘"的说明；本地方案和演示模式无需密钥。
3. **完成并开始**：显示人话配置摘要，一键应用并启动大脑；提供「试一个安全示例任务」按钮，直接以 dry-run 运行。

顶部还有「一键用推荐配置」。所有高级参数模型都收在页面下方的 **「高级设置与控制台」折叠区**，新手不用接触，进阶用户可随时展开。错误提示尽量说人话（例如密钥无效、依赖缺失会给出安装命令），而不是直接抛 traceback。

## 能做什么

| 区域 | 能力 | 复用的上游实现 |
|---|---|---|
| 模型与密钥 | 从公开目录加载模型，显示成功率/安全性标记，支持搜索与排序，单模型连通性测试；选择 planner、decider、STT；密钥只在进程内存中 | `freefall models --json`、`model_picks.json`、`config.DEFAULT_KEY_ENVS` |
| 配置保存 | 顶层行级写入 `%APPDATA%\Freefall\config.toml`，保留原有表、注释与格式，原子替换并留 `.bak`；白名单字段与校验，不写密钥 | `freefall.config` 的加载顺序与安全约束 |
| 应用选择 | 列出运行中的 `.exe`，点击选择 `--private` 绑定目标；提示被客户端拒绝的外壳应用 | Windows 客户端的 `--private` 语义 |
| 大脑与运行 | 启动/停止本地 brain，输入任务，dry-run 或 live，实时查看输出 | `freefall serve`、`freefall-windows` / `freefall run` |
| 健康检查 | 直接运行 doctor（可选 ping）与 replay | `freefall doctor`、`freefall replay` |

## Windows 配置路径

上游原本只读 `~/.config/freefall/config.toml` 和工作目录的 `freefall.toml`。本改造在 Windows 上把 `%APPDATA%\Freefall\config.toml` 加入并且放在最高优先级，旧路径继续作为回退；工作目录文件仍最后加载且保持不可信限制（不能指定模型、端点或削弱安全检查）。

## 安全边界

- **密钥不落盘**：页面里输入的密钥只存在控制台进程内存中，启动子进程时通过环境变量注入；导出的 `.env` 模板只有变量名，没有值。
- **不执行任意命令**：子进程命令是固定白名单，参数由页面显式提供。
- **写操作需要 CSRF token**；服务只绑定 `127.0.0.1`，并校验 `Host` / `Origin` 以防 DNS rebinding 与跨站请求。
- **严格 CSP**：`script-src 'self'`，前端 JS 为独立文件，无内联脚本；拒绝被嵌入 iframe。
- **配置白名单与范围校验**：`confirmations`、`risk_check`、`base_urls`、`codex_bin` 等安全敏感字段不能在面板里修改；数值、模型格式与 `--private` 名称均做校验；同时只允许一个活跃任务。
- **审计不敏感**：内存审计只记录方法、路径与状态码，不记录密钥或任务文本。详见 [SECURITY-CONSOLE.md](../SECURITY-CONSOLE.md)。
- dry-run 是默认模式；live 模式仍遵循上游的确认与安全门。

## 已知限制

- 本机没有安装上游依赖时，`doctor` / `models` 仍能显示上游的报错文本；模型列表会回退到内置的 `model_picks.json`。
- 控制台不提供 push-to-talk  microphone 采集；语音输入请使用上游 CLI/app。
- Windows MSI 尚未签名；客户端的 drive 模式仍被上游客户端拒绝（其 README 中的 TODO）。
