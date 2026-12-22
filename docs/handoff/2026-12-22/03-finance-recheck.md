# 2026-12-22 · P0 单品经营日报重查

[上一份交接](02-chat-receipts.md) · integration/aura-mcp · 基线 f38daad，代码 f31e5b8。用 git status -sb、git log -2 和 git ls-remote origin refs/heads/integration/aura-mcp 核对交接提交及同步状态。

本轮按用户要求验证同商品、同日期、同来源的经营日报重查。整店缺数不得推断单品缺数。[复现与验收](../../verification/2026-12-22/finance-recheck.md)包含 12 月 8 日原造数反例、变更后追问、调查两期、权限及不匹配测试。离线编译和 276 项测试通过。未测网页、正式库、真实模型或外部数据。仅支持限定句式和紧邻的单一结构化来源，不能从旧会话正文推定查询范围。

下一步按[P0 计划](../../design/2026-12-21/assistant-receipts.md)继续核对广告归因与预算变更证据。先读 app/services/plan_evidence.py、app/agents/finance_recheck.py 和[反馈反例](../../verification/2026-12-21/ad-feedback.md)。隔离验证经营推广费和归因花费不互换，缺少实际修改记录时不得断言调过预算，说明样本提示阈值的出处。保持当前对话，尚未切换。

无后台测试待接管，无其他未提交业务工作。保留测试站及会话，不重购京东样本，不根据历史付费调用追加请求。

> 继续 AURA，核对导航和 Git 现场，从 P0 广告归因与预算变更证据的离线反例开始。
