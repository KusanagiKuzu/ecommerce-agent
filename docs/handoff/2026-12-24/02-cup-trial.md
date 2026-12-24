# 2026-12-24 · 真实模型虚构业务问答与单款模拟试价

[上一份交接](01-jd-recovery.md) · [实测和复现](../../verification/2026-12-24/cup-trial.md) · [路线](../../design/2026-12-23/stage-roadmap.md)

- integration/aura-mcp 基线 6a19b52。faa41d5 增加固定合成问答验证，e6f4e9e 接入主动建案、单款模拟关联、审批、日结和复盘。用户已授权推至 KusanagiKuzu/ecommerce-agent 同名分支。核对 git status -sb、git log -4 和 git ls-remote origin refs/heads/integration/aura-mcp。
- 阶段 0 已实测真实 Chrome、后端、隔离 PostgreSQL、两次 DeepSeek 和一次本机模拟 MCP 工具，重建应用可读取关注与回答。KlearData 控制台余额充足，免费用量工具另行通过。尚无同期真实可比价，不能宣称正式模型业务路由或供应商商品采集通过。新题授权已用完。保留本机 cup-exercise.sent 及所有旧标记，禁止重发、换源、代批或添加在线参数。旧超时问题仍无最终计量。
- 阶段 2–4 通过单款副本演练，305 项测试通过。常驻站 http://127.0.0.1:18770/assistant 已加载新版并实测只读“分析竞品”。Docker 与两个库继续运行，常驻站无外部模型和自动采集。仅临时副本批准过模拟方案，已退出。常驻站未关联或改价。不要在常驻站代替用户批准。
- 下一步先查 app/routes/competitors.py、app/services/simulated_prices.py、order_investigations.py、chat_evidence.py。把真实关注和 SKU 关联单独持久化，核对店铺归属、工具权限与快照时效，使用已授权历史样本，不把模拟 A 当真实商品。再补审批后撤权或关闭调查时的暂停及人工接管、缺报回填、复盘证据快照和多方案恢复。以原案重新打开、无重复请求、证据变化可解释为通过标准。阶段 6 前不邀请真人。
- 仅本机保留 local-evaluations 下的密钥、回执、日志及原有 frontend/src/api/businessPlans.ts、frontend/src/components/operations/InvestigationPanel.tsx、frontend/src/components/operations/PlanPanel.tsx、scripts/qa_skills_browser.py、scripts/qa_first_use.py、tests/first_use.js。未切换对话。

> 继续 AURA，核实当前交接和现场。保留常驻站及所有费用标记，先补阶段 0 的真实证据缺口和关注关联，再完善单款审批与到期复盘，禁止重发和代批。
