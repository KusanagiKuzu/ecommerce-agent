# 2026-12-18 · 接续广告复盘开发

[上一份交接](02-ad-review.md) · 分支 feat/ad-review-evaluation · 本次文档修改前基线 5b9db10

已建立[换对话规则](../README.md)。本轮仅调整项目约定和文档，运行 python scripts/check_docs.py。应用验证沿用[上轮结果](../../verification/2026-12-18/ad-review.md)，未调用真实模型。开始本轮时工作区干净，无本轮遗留的后台操作或需要重试的外部动作。

建议此处开启新对话。离线评测 A4a 已完成，下一项可独立开发。先读[路线图 A4b、A5](../../aura_agent_roadmap.md)和[查询审批用例](../../approval_scenarios.md)。若已有明确授权的模型环境，继续 A4b。否则直接做 A5，先读 app/agents/tools.py 和 tests/test_chat_approval_flow.py，补指定历史区间与审批范围的回归测试，再实现查询。

验收重点为历史区间不能替换成最近两周，区间变化不能沿用旧参数授权，拒绝后查询执行零次。同步调整历史案例的评测预期。保留原分支的安全处理，勿重新合入旧版启动文档。

> 继续 AURA。读 AGENTS.md 和 docs/README.md 的当前交接，核对 Git 状态。优先推进可离线验证的 A5，不调用付费接口。
