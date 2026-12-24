# 2026-12-24 · 自然追问与组合结算复核

[上一份交接](08-jd-memory.md) · [测试及限制](../../verification/2026-12-24/jd-dialogue.md) · [批准路线](../../design/2026-12-23/stage-roadmap.md)

- integration/aura-mcp 基线 644ffe4。1c4af08 复核和经验，e80e9a8 自然追问，b28744d 浏览器验收。用户授权推送 KusanagiKuzu/ecommerce-agent 同名分支，先查 git status -sb、git log -5、git ls-remote origin refs/heads/integration/aura-mcp。
- 两个新虚构问题已完成真实模型路由，分别 157 和 153 tokens。不得重跑 once 或旧 live，不删除或覆盖 local-evaluations/jd-sim-v1 中 dialogue.sent、dialogue-new.log、trial-evidence.sent、trial-evidence.log 或其他费用记录。本轮没有 KlearData 请求，不重发或轮询旧详情，不代批、不换源。实际京东价格及促销未知，旧模型超时费用未核清。密钥和原始数据仅本地。
- 常驻 http://127.0.0.1:18770/tasks 进程 17876，两个数据库运行，常驻关闭模型及外部采集。未提交常驻审批。临时 Chrome 与副本退出。原有 frontend/src/api/businessPlans.ts、frontend/src/components/operations/InvestigationPanel.tsx、frontend/src/components/operations/PlanPanel.tsx、scripts/qa_skills_browser.py、scripts/qa_first_use.py、tests/first_use.js 六项未提交。留在当前对话。
- 继续读 jd_dialogue.py、order_investigations.py、jd_experience.py 和 qa_price_trial.py。下一步离线扩展多案歧义及多款追问，检验跨权限和缺证停止。阶段 5 继续验证协作角色是否补充独立证据。阶段 6 已覆盖单款受限主线，未完成整体自由交互与跨场景验收，暂不邀请真人。

> 继续 AURA，按交接推进多案追问和跨场景验收，保留原决策及全部费用标记。
