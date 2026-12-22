# 2026-12-22 · P0 广告证据

[上一份交接](04-live.md) · integration/aura-mcp · 基线 afd84d7，代码 6fae9b2。接手用 git status -sb、git log -2 和远端分支核对同步。

[验证记录](../../verification/2026-12-22/ad-evidence.md)已覆盖经营与归因口径、每笔成本、缺少预算变更记录和样本提示出处。279 项门禁通过。浏览器、Docker PostgreSQL 临时库和真实 DeepSeek 联测使用模拟历史快照，模型一次 574 Tokens。未对真实广告账户执行操作。没有预算变更流水接入，不能肯定修改或未修改。中文措辞保护仍有局限。

下一步按[回执计划](../../design/2026-12-21/assistant-receipts.md)收尾 P0 多轮证据关联。读 app/memory/service.py、app/agents/finance_recheck.py 和 tests/test_plan_chat.py。先测多来源、换店换轮、旧记录和撤权后的追问，不得误用历史答复或静默改期。继续执行离线门禁及限额真实联测。

本轮留在当前对话。临时站与临时库已清理，无运行中的测试。Docker 和日常 PostgreSQL 保持运行，接手时复核。不得重放本次模型请求、重购京东样本或代批计划。

> 继续 AURA，核对导航和 Git 状态，从 P0 多轮证据关联、历史回放与撤权反例开始。
