# Changelog

本文件记录本衍生版相对上游 `67d3757` 的变更。上游自身的版本历史见 [README.md](README.md) 与上游仓库。

## 1.1.0 — 2026-12-21

### 新增
- 参考 Claude Desktop / Cursor / LM Studio 的首次启动体验，新增**新手三步向导**（默认首屏）：选使用方式 → 填密钥并测试 → 完成并开始；提供「一键用推荐配置」、方案申请链接、人话错误提示、完成后示例任务
- 向导方案默认使用离线 `local` 安全检查，用户只需准备一个模型密钥
- `/api/quickstart` 与 `/api/quickstart/apply` 接口；原有功能面板收进「高级设置」折叠区
- smoke 检查扩展到 38 项，覆盖向导接口与密钥仅内存约束

## 1.0.0 — 2026-12-21

### 新增
- Windows 可视化配置中心 `tools/freefall_console.py` + `tools/console/index.html`、`app.js`：
  - 模型目录加载（复用 `freefall models --json`）、离线回退到内置 `model_picks.json` 基准
  - 模型搜索、按成功率/安全率排序、单个模型连通性测试（可选，可能计费）
  - planner / decider / STT 可视化配置与格式校验
  - 会话级 API 密钥管理（仅进程内存，注入子进程，不写磁盘）
  - Windows 运行中进程枚举，供 `--private` 绑定选择
  - 本地 brain 启动/停止、dry-run / live 任务与实时输出、最近任务记录
  - 直接调用上游 `doctor`、`doctor --ping`、`replay`
- 一键启动器 `tools\启动控制台.cmd` 与可选快捷方式安装脚本 `tools/install-console.ps1`
- 无依赖验证脚本 `tools/smoke_test.py`（33 项检查）与 `pytest` 用例
- GitHub Actions 工作流 `.github/workflows/console.yml`（Windows + Ubuntu）

### 变更
- `src/freefall/config.py`：Windows 配置查找顺序新增 `%APPDATA%\Freefall\config.toml` 并置于首位，保留 `~/.config/freefall/config.toml` 与工作目录 `freefall.toml`（不可信限制不变）

### 安全
- 仅监听 127.0.0.1；Host / Origin 校验防 DNS rebinding 与跨站写入
- 写操作 CSRF token；严格 CSP（`script-src 'self'`，外部 JS）
- 配置文件顶层行级更新：保留原有表、注释与格式，原子写入并保留 `.bak`
- 配置字段白名单、数值范围与模型格式校验、并发任务限制与运行记录过期清理
- 内存审计日志不记录密钥或任务文本
