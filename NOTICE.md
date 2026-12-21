# Notice / 衍生项目声明

本项目 `freefall-win-console` 衍生自 [walidboulanouar/freefall](https://github.com/walidboulanouar/freefall)，基于默认分支 `main` 的提交 `67d375713405aab12cea4bc5eadab121d822af71`（2026-12-21）。

- 上游许可：MIT License，Copyright (c) 2026 Freefall contributors（见 [LICENSE](LICENSE)）。
- 本项目沿用 MIT 许可，并完整保留上述版权与许可声明。
- 本项目是**社区衍生版，并非上游官方发布**；上游商标、名称与文档版权归原作者所有。
- 相对上游的修改集中在这几处：
  1. `src/freefall/config.py`：Windows 上新增 `%APPDATA%\Freefall\config.toml` 为最高优先级配置路径，保留旧路径回退。
  2. 新增 `tools/` 下的 Windows 可视化配置中心（纯标准库实现，不引入新第三方依赖）。
  3. 新增 `docs/` 下的改造报告与控制台使用说明、`tests/` 下的针对性测试、`.github/workflows/console.yml` CI。
  4. `README.md` 顶部增加本衍生版说明，其余上游内容保持原样。
- 上游的 brain、安全门、确认机制、Windows 客户端与各模型适配器未改动。

上游仍是 Windows / Linux preview 阶段：MSI 未签名，Drive 模式在 Windows 客户端中仍被拒绝。本衍生版不绕过任何上游安全限制。
