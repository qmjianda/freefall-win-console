# Windows 控制台安全边界

本文件补充 [SECURITY.md](SECURITY.md)，说明本衍生版新增的 `tools/freefall_console.py` 的安全模型。上游的 screen/voice/输入安全保证仍然完全适用。

## 威胁模型

控制台是在用户本机 `127.0.0.1` 上运行的配置面板，与上游 brain 一样拥有启动子进程和注入会话密钥的能力。因此它假定：**同一台机器上的浏览器页面/本机进程是可信边界之外**。据此实现以下控制：

| 控制 | 实现 |
|---|---|
| 网络暴露面 | 固定绑定 `127.0.0.1`，不提供 `--host`；校验 `Host` 与 `Origin`，拒绝 DNS rebinding 与跨站请求（403） |
| 写入鉴权 | 所有 POST/DELETE 要求服务端生成的 CSRF token（`secrets.compare_digest`） |
| 内容安全 | 严格 CSP：`default-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'`，JS 独立文件，无内联脚本；`X-Frame-Options: DENY`、`Referrer-Policy: no-referrer` |
| 密钥处理 | 输入的密钥只存在控制台进程内存，仅通过子进程环境变量注入；**不写配置文件、不写日志、不出现在审计记录里**；关闭控制台即消失 |
| 配置写入 | 顶层只允许 `EDITABLE` 白名单字段；`confirmations`、`risk_check`、`keys`、`codex_bin` 等安全敏感字段不可改；`[base_urls]` 通过专用接口按厂商白名单更新（`/api/base-url` 或完成向导），行级更新保留其他表与注释并做 TOML 往返校验；先写临时文件再原子替换，并保留 `.toml.bak` |
| 自定义端点 | 沿用上游 `config.check_base_url`：仅 http/https、URL 内禁止凭据、非本机明文 http 拒绝；测试连接时通过 `FREEFALL_<VENDOR>_BASE_URL` 仅注入子进程环境，不提前写盘 |
| 子进程 | 固定命令白名单，无 shell、无任意命令执行；`--private` 名称正则校验并沿用上游拒绝列表（如 `WindowsTerminal`、`ApplicationFrameHost`） |
| 资源上限 | 请求体 ≤ 64 KB、任务文本 ≤ 2000 字符、密钥 ≤ 512 字符、接口地址 ≤ 512 字符、同时仅 1 个活跃任务、最多 20 条运行记录、10 分钟过期清理、最多 200 条审计 |
| 依赖 | 只用 Python 标准库；不新增第三方依赖，不改动上游固定依赖与 MSI 哈希锁 |

## 已知限制

- 本地回环 HTTP 为明文；与 `127.0.0.1` 上的所有工具一样，同机特权进程可以读取本机流量。不要用管理员权限运行控制台，也不要把它暴露到局域网。
- 本控制台不会绕过 Windows 客户端对 `--mode drive` 的拒绝，也不会修改上游的确认与安全门设置。
- 任务文本会出现在子进程命令行与 `runs/*.jsonl` Timing 日志中（上游行为），请按 [SECURITY.md](SECURITY.md) 妥善保管 `runs/`。

## 报告漏洞

请通过本仓库的私有安全公告（Security Advisory）报告，不要开公开 issue；沿用上游 7 天回复目标。
