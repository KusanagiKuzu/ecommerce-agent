# 2026-12-24 · 模拟经营审批与组合复盘

[上一份交接](06-jd-center.md) · [本轮验证与命令](../../verification/2026-12-24/jd-actions.md) · [批准路线](../../design/2026-12-23/stage-roadmap.md)

- integration/aura-mcp 基线 940f604。d30b66b 版本审批、人工复核及单项分账，87ad31a 任务中心草稿与 Chrome 验收，140605d 券与广告组合。授权推送 KusanagiKuzu/ecommerce-agent 同名分支。核对 git status -sb、git log -5、git ls-remote origin refs/heads/integration/aura-mcp。
- 仅离线与隔离演练。真实京东价格促销未知，模型历史超时费用待核实。KlearData 白款与藏蓝款授权已用完，不轮询、重发、换源、代批或删除标记。原任务临时连接错误有限重读仅适用于未来获准任务。密钥、用量、回执和日志只留本机 local-evaluations/jd-sim-v1。
- Docker Desktop 和两个 PostgreSQL 容器已恢复。http://127.0.0.1:18770/tasks 已加载组合功能，进程 28696，外部模型和自动采集关闭。未操作常驻审批，临时站已退出。原有 frontend/src/api/businessPlans.ts、frontend/src/components/operations/InvestigationPanel.tsx、frontend/src/components/operations/PlanPanel.tsx、scripts/qa_skills_browser.py、scripts/qa_first_use.py、tests/first_use.js 六项未提交。仍在当前对话。
- 下一步读 simulated_campaigns.py、simulated_prices.py、order_investigations.py 及 TrialTasks.tsx。优先把券和广告日报修订纳入人工复核，按原回执校验发券核销及花费。阶段 5 继续分离事实、决策、经验，验证撤回与撤权。阶段 6 还缺自然交互下的真实模型、MCP 和跨场景回归。未通过前不邀请真人。

> 继续 AURA，沿组合复盘交接推进结算差异复核与可撤回经验，保留常驻站和全部费用标记。
