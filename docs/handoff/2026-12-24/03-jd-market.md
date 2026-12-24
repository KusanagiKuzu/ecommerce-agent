# 2026-12-24 · 京东历史候选关联与试价接管

[上一份交接](02-cup-trial.md) · [验证与复现](../../verification/2026-12-24/jd-market.md) · [阶段路线](../../design/2026-12-23/stage-roadmap.md)

- integration/aura-mcp 基线 b23254f。db45bc8 接入历史候选关联，ded0d79 保存日结回执并处理停止和关案。按用户授权仅推至 KusanagiKuzu/ecommerce-agent 同名分支。核对 git status -sb、git log -4 和 git ls-remote origin refs/heads/integration/aura-mcp。
- 阶段 0 官方京东搜索实查已成功，单次新授权已使用，实际 3 积分。三款真实历史候选无同期可比价。保留 local-evaluations/jd-sim-v1 下 cups500.sent、cups500.json、预览和原有标记，仅本机使用。不要重发、换源、代批或追加在线参数。旧详情未执行，旧模型超时最终费用未核清。
- 阶段 3–4 已在临时副本实测持久化关联与负向试价结果。常驻 http://127.0.0.1:18770/assistant 已加载，Chrome 只读核实三款候选未关联，未批准试价。Docker、日常库、隔离库和站点保持运行。外部模型与自动采集关闭。临时浏览器与副本已退出。
- 下一步读 app/services/jd_market.py、simulated_prices.py、chat_evidence.py 和 app/routes/competitors.py。完善已关联关注的快照更新、规格与券条件校验、缺报回填和多版本方案。先用隔离样本验证过期、跨店、撤权不混用，不为补证据自动联网。阶段 6 完整验收前不邀请真人。
- 原有 frontend/src/api/businessPlans.ts、frontend/src/components/operations/InvestigationPanel.tsx、frontend/src/components/operations/PlanPanel.tsx、scripts/qa_skills_browser.py、scripts/qa_first_use.py、tests/first_use.js 仍保留在本机，未提交。未切换对话。

> 继续 AURA，核对当前交接和本机服务，复用京东历史候选，禁止重复付费。补齐已关联关注快照的可比条件、证据更新和试价异常复盘。
