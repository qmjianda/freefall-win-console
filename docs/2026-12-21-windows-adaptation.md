# Windows 友好的模型配置与可视化改造：复用判断报告

- 日期：2026-12-21
- 上游：`walidboulanouar/freefall`，默认分支 `main`，阅读提交 `67d375713405aab12cea4bc5eadab121d822af71`（MIT，未归档，2026-12-21 仍有推送，37,615 stars）
- 本地副本：`D:/Project/freewall-win`，来源 GitHub API tarball（git 直连因 schannel 中断，改用 API）

## 1. 基线：项目实际是什么

| 项 | 以源码核实的结果 |
|---|---|
| 形态 | Python brain（`src/freefall`，精确固定依赖）+ Rust Windows 客户端（`clients/windows`）+ macOS SwiftUI app（`app/`）。Windows 是 preview，MSI 未签名。 |
| 模型配置 | `vendor:model` 字符串。`Config` 默认 planner `openrouter:anthropic/claude-haiku-5.5`、decider `openai:gpt-6-luna`（`src/freefall/config.py:187-189`）。加载顺序：默认值 → 用户 TOML → CWD `freefall.toml` → `FREEFALL_*` 环境变量 → CLI 参数（`config.py:1-11,73-76,541-560`）。密钥只从环境变量读，不写盘（`config.py:8-10,310-316`）。 |
| Windows 配置路径 | 上游只有 Unix 风格的 `~/.config/freefall/config.toml`，没有 `%APPDATA%`（`config.py:73-76`）。 |
| 已存在的可视化/选择能力 | `freefall models --json` 明确是「for the app's model picker」（`cli.py:1507-1514`），`catalog.to_json` 给机器可读列表（`catalog.py:261-268`）；内置 `model_picks.json` 带成功率/安全率/延迟/成本；`doctor`、`replay`、`bench` 提供文本化状态与时序。 |
| Windows 交互 | 客户端是命令行，Start 菜单用 `freefall.cmd` 循环问任务（`clients/windows/packaging/freefall.cmd`）；`--private APP` 要用户自己给 exe 名；没有 GUI 配置界面。Windows 客户端明确拒绝 `--mode drive`（`clients/windows/README.md:70-74`）。 |

### 缺口（按真实数据流）

1. **配置模型难**：Windows 用户要理解 `vendor:model`、手动编辑隐藏目录里的 TOML 或设置环境变量，且不知道哪个模型通过安全评测。上游已有答案（`models --json` + `model_picks.json`），只是 Windows 侧没有界面消费它。
2. **路径不符合平台习惯**：配置藏在 `C:\Users\<用户>\.config\freefall\`，而不是 Windows 用户和工具会去找的 `%APPDATA%\Freefall\`。
3. **状态不可见**：模型、密钥、brain、权限与运行记录分散在多个命令的输出里；Windows 没有 Mac app 的 Settings/Popover。

必须保留的行为：上游的安全门、确认机制、密钥不落盘、CWD 配置不可信限制、dry-run 默认。

## 2. 候选搜索与评估

检索日期 2026-12-21，使用 GitHub 官方接口。`gh search repos "local web ui configuration panel python"`、`gh search code "starlette StaticFiles uvicorn config panel"` 等查询在本环境返回空数组；不据此判定「生态里没有」，改用 `gh api repos/<owner>/<repo>` 逐项核实已知候选的元数据与许可。

| 候选 | 具体借鉴内容 | 许可 / 元数据（2026-12-21） | 适配判断 | 验证层级 | 决定 |
|---|---|---|---|---|---|
| 上游自身：`models --json` + `model_picks.json` | 模型目录与基准标记 | MIT，同仓库固定提交 | 数据源、字段语义、安全评测标记与本项目完全一致；已为 Mac app 的 picker 设计 | 1 源码核查 + 2 局部实测（HTTP 接口） | **采用** |
| 上游已有依赖 `starlette` / `uvicorn` | 本地 HTTP 服务 | MIT / BSD-3，`pyproject.toml:46-49` 已固定 | 依赖已在 brain 中，无需新增；但控制台需能在没有安装这些依赖的干净 Windows/嵌入 Python 上启动 | 1 源码核查 | **不采用做 UI 框架**；改用标准库 `http.server`，理由见下 |
| `zauberzeug/nicegui` | Python 写 Web UI | MIT，16,417 stars，2026-12-21 有推送 | 会引入 FastAPI/uvicorn 等新依赖；本项目对注入型工具的依赖是精确固定并做 MSI 哈希锁的，新增依赖会破坏锁文件与签名验证流程 | 1 元数据核查 | **不采用** |
| `r0x0r/pywebview` | 原生窗口 + HTML/JS | BSD-3-Clause，6,208 stars | 需要 WebView2/系统 WebView，增加 MSI 运行时假设；项目已明确客户端静态链接 CRT 以避免运行时依赖 | 1 元数据核查 | **不采用** |
| `Textualize/textual` | 终端 UI | MIT，37,943 stars | 终端界面不满足「可视化」；且新增依赖同上 | 1 元数据核查 | **不采用** |
| 上游 macOS SwiftUI Settings / Onboarding | 交互流程与信息披露文案 | MIT，同仓库 | `app/Sources/FreefallApp/SettingsView.swift`、`Onboarding*.swift` 是 AppKit/SwiftUI，无法在 Windows 复用代码；只借鉴「先披露后授权、模型选择、dry-run 预览」的流程 | 1 源码核查 | **借鉴设计，不复制代码** |
| 成熟桌面/AI 软件的首次启动体验（Claude Desktop、Cursor、LM Studio；开源对照 Open WebUI 161.6k stars、AnythingLLM 69.5k stars、Ollama 190.9k stars） | 大卡片方案选择、单一密钥输入、申请链接与连通性测试、一键推荐、高级设置折叠、人话错误提示 | Open WebUI `NOASSERTION`，AnythingLLM / Ollama MIT（2026-12-21 元数据） | 只借鉴交互范式，不引入其前端框架或运行时；把「vendor:model / decider / STT」等术语藏进折叠区，默认只暴露三步决策 | 1 元数据核查 + 2 局部实测 | **借鉴设计，已落地为 3 步向导** |

结论：最高价值的复用来自**项目自身已经写好的模型目录接口与配置加载器**。外部 GUI 框架都要求引入新运行时依赖，与本项目「精确固定依赖 + 哈希锁 MSI」的约束冲突，因此不引入。

## 3. 已完成的改造

### 3.1 Windows 配置路径（`src/freefall/config.py`）

在 Windows 上把 `%APPDATA%\Freefall\config.toml` 插入 `CONFIG_PATHS[0]`，保留 `~/.config/freefall/config.toml` 作为旧安装回退，CWD 文件仍在最后且仍受 `CWD_CONFIG_UNTRUSTED` 限制。`load_config` 的调用方式未改，因此现有 monkeypatch `CONFIG_PATHS` 的测试语义保持不变。

固定证据：`config.py:1-11`（加载顺序文档）、`:73-82`（路径构造）。

### 3.2 本地可视化配置中心（新增）

| 文件 | 作用 |
|---|---|
| `tools/freefall_console.py` | 标准库 HTTP 服务（127.0.0.1），复用 `freefall.cli` 的 `models/doctor/replay/run/serve`；Host/Origin 校验、CSRF、严格 CSP、命令与配置白名单、资源上限、审计；配置顶层行级更新保留表与注释，原子写入并留 `.bak`；依赖自检。 |
| `tools/console/index.html`、`app.js` | 单页界面：推荐模型卡片、公开模型目录（搜索/排序/单模型测试）、planner/decider/STT、会话密钥、进程选择、brain 与任务运行、运行历史、doctor/replay 输出、依赖缺失引导。 |
| `tools/启动控制台.cmd`、`tools/install-console.ps1` | 双击启动；可选创建开始菜单/桌面快捷方式（无需管理员权限）。 |
| `tools/smoke_test.py` | 无第三方依赖的 50 项验证脚本。 |
| `tests/test_config_windows_path.py`、`tests/test_windows_console.py` | pytest 用例。 |
| `.github/workflows/console.yml` | Windows + Ubuntu CI，遵循上游 workflow 策略（pinned actions、只读权限、job 超时）。 |
| `docs/WINDOWS_CONSOLE.md`、`SECURITY-CONSOLE.md`、`NOTICE.md`、`CHANGELOG.md` | 使用、安全边界、衍生许可声明与变更记录。 |

明确**没有**重造的部分：brain 协议、safety gate、确认机制、截图/输入后端、模型适配器、密钥存储策略。控制台只是这些能力的配置与展示层。

### 3.3 测试（新增）

- `tests/test_config_windows_path.py`：Windows 路径优先级与旧路径回退。
- `tests/test_windows_console.py`：密钥只注入子进程、TOML 序列化、配置白名单与备份、拒绝错误类型、HTTP overview 与 CSRF、首页可访问。
- `tools/smoke_test.py`：无第三方依赖的等价验证，已在本机通过（见第 4 节）。

## 4. 验证结果

> 本节的层级按技能定义标注；未跑通的项目不写成通过。

- **1 源码核查**：已读上游 `README.md`、`config.py`、`cli.py`、`catalog.py`、`clients/windows/README.md`、`clients/windows/packaging/freefall.cmd`、`pyproject.toml`，固定提交 `67d3757...`。
- **2 局部实测**：
  - `PYTHONPATH=src python -m freefall.cli --version` → `freefall 0.3.0`（修改 docstring 后无 SyntaxWarning）。
  - 修改 docstring 前 `%APPDATA%\Freefall` 触发 `SyntaxWarning: invalid escape sequence '\F'`，已用 `\\F` 修正。
  - `python tools/smoke_test.py`：**50 项检查全部通过**。在初版 16 项（路径优先级、旧路径回退、CWD 末尾、白名单写入、密钥不写盘、安全字段拒绝、备份、overview、内置基准、首页、CSRF 403、密钥注入子进程、模型离线降级、应用列表）基础上，商业级加固新增 17 项：TOML 表/注释保真、格式与数值校验、bool 不作 int、不可信 Host 403、跨源写入 403、外部 JS 与严格 CSP、5 类非法运行参数 400、diagnostics/audit、空密钥拒绝；1.1.0 新手向导新增 5 项：方案列表、演示方案应用、推荐方案应用、密钥仅内存、未知方案拒绝；1.2.0 重设计+自定义端点新增 12 项：设计 token 与新字段、密钥映射回退、`[base_urls]` 表级保真、DeepSeek/OpenCode/自定义方案、会话 URL+密钥内存注入、明文 http 与 URL 凭据拒绝、模型 ID 必填、自定义方案应用与密钥不落盘、OpenCode Zen 应用、恢复默认地址。脚本只用标准库，可在干净 Windows 上直接运行。
  - `python scripts/ci/gate.py workflows` → `workflows: ok`（新增 CI 满足上游 workflow 策略）。
  - 新增 `tests/test_config_windows_path.py` 与 `tests/test_windows_console.py` 供有 pytest 的环境使用；当前机器没有 pytest，故以无依赖 smoke 脚本执行等价验证。
- **3 集成验证**：**未做**。需要真实 Windows 桌面、可访问的模型服务与有效密钥，才能验证端到端运行、Live 模式与 MSI 安装。
- **4 待验证 / 不采用**：外部 GUI 框架（NiceGUI/pywebview/Textual）按第 2 节的依赖成本不采用；`--mode drive` 仍是上游客户端的拒绝项，控制台不绕过。

未验证范围：真实屏幕捕获与输入注入、Esc twice  takeover、ChatGPT 登录、语音麦克风、Live 多模态、MSI 签名与 Smart App Control 行为。

## 5. 后续工作（按收益 / 成本排序）

1. 在装有上游完整依赖的 Windows 机器上运行 `pytest tests/test_config_windows_path.py tests/test_windows_console.py`，再手动走一遍「加载模型目录 → 选择模型 → 保存 → 启动 brain → dry-run」。
2. 把控制台打进 MSI：新增 `bin\freefall-console.cmd`，让 Start 菜单同时提供「Freefall Console」。
3. 若确认要保留 GUI 框架方案，再评估把 `starlette` 变成控制台的正式依赖并同步 MSI 哈希锁——当前标准库方案无需这一步。
4. 用真实模型做一次 doctor --ping 与 dry-run，记录延迟与确认行为，再考虑是否把 benchmark 图表接进界面。
