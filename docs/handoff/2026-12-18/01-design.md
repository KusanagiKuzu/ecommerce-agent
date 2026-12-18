# 2026-12-18 · 设计与开发基线

首次交接。记录时分支 feat/assistant-tool-approvals，HEAD 97afc89。工作区存在未提交的审批、两期复盘、角色、前端配置、测试及资料改动，接手时用 git status -sb 重新核对。不要仅凭 HEAD 推断进度。

- 已建立[导航与六份设计草案](../../README.md)、[文档决策](../../decisions/2026-12-18/001-documentation.md)和[验证基线](../../verification/2026-12-18/baseline.md)。本轮未实施应用重构、界面原型或 MCP 安装。
- 现有[路线图](../../aura_agent_roadmap.md)记录 A1–A3 完成。延续开发时先读 [Agent Loop](../../design/2026-12-18/04-agent-loop.md)、[审批用例](../../approval_scenarios.md)与 [HTTP 测试](../../../tests/test_chat_approval_flow.py)。下一步 A4，固定两组数据和五类提问，独立记录工具选择、时间范围、拒绝及回答错误。历史日期尚无支持时须明确说明。
- 如果任务转向前端，读[界面设计](../../design/2026-12-18/06-frontend.md)，用同一组模拟数据比较两种布局，再决定共用组件改动。尚无确认的视觉稿。
- 风险包括重算覆盖旧告警、租户范围和重启恢复未验证。设计建议优先建立调查快照。未取得真实广告报表前仅验证模拟契约。
- 文档验证命令为 `python scripts/check_docs.py`。首次交接没有上一份记录。
