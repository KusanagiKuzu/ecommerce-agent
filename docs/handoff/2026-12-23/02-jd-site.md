# 2026-12-23 · 京东模拟店持久化与掉单追问

[上一份交接](01-stage0.md) · integration/aura-mcp · 基线 c17a89b，功能提交 9650f57、dca61a4、50a87c5、492d652、af6be10。先核对 git status -sb、git log -7 与 git ls-remote origin refs/heads/integration/aura-mcp。

- 沿用[已批准规划](../../design/2026-12-23/aura-plan.md)及[阶段 0–7](../../design/2026-12-23/stage-roadmap.md)。[网页实测、命令和限制](../../verification/2026-12-23/jd-site.md)。阶段 0 尚未完整通过。京东模拟店已独立持久化，36 款 180 天，日报、调查 worker 轮询、三日报告、自动建案、掉单算术拆分和窄屏恢复均有实测。没有操作真实店铺。阶段 6 前不邀请真人。
- **禁止重复计费。** 上轮近期经营问题、12 月 21 日商品查询及本轮历史候选问题均不可重发。后者真实模型触发本机只读 MCP 回放一次，未取得最终回答及计量，保留本机 history-query.sent。不要运行 --live，供应商余额不明，不切源、不升档、不代批。仅脚本默认和 --history 是离线回归。
- 先查 app/services/chat_tasks.py 的异常与关闭记录、scripts/qa_jd_site.py 和隔离库已保存回执。使用离线故障重放定位真实模型读工具后未完成的问题。只有核实历史用量且有新的验收目标时才考虑新联测。先验证工具命中、来源、答案、计量都可恢复，不以离线回放补记真实模型通过。
- 可独立推进模拟店加速副本决策暂停与真实审批连接、跨天追问和调查证据更新。先读 app/services/simulated_store.py、order_investigations.py、app/services/chat_evidence.py。现有聚合报告按模拟经营日取两期，当前只有模拟站经营汇报和调查会话匹配部分追问。随后按阶段 3 的关联和授权边界引入竞品。真实样本无已核实同规格价格，补充模拟证据须逐项标明。仍需按实际生效日验收调价复盘。
- 独立容器 aura-jd-sim-v1 保留运行，日常库健康。网页测试已结束。密钥、样本、计费标记只在已忽略的 local-evaluations 中，禁止上传、重建或删除。P01 未接管。本轮不碰原有六个文件，仍为 frontend/src/api/businessPlans.ts、frontend/src/components/operations/InvestigationPanel.tsx、PlanPanel.tsx、scripts/qa_skills_browser.py、scripts/qa_first_use.py、tests/first_use.js。未新建对话。

> 继续 AURA，按导航核对当前现场。先复核同站模型中断与计费记录，禁止重发，再推进模拟京东掉单调查、授权竞品证据及调价复盘。阶段 6 前不邀请真人。

同步状态：本轮代码及首份记录已在本地提交至 1ba5f9f。自动审批拒绝推送至 KusanagiKuzu/ecommerce-agent 的 integration/aura-mcp，原因是无法确认外部仓库归属和具体发布授权。未通过其他渠道上传。需确认该目的地后再推送，包括本条交接更新。接手时先核对远端差异。
