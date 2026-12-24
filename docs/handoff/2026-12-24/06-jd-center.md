# 2026-12-24 · 经营任务中心与读取恢复

[上一份交接](05-jd-review.md) · [验证和命令](../../verification/2026-12-24/jd-center.md) · [批准路线](../../design/2026-12-23/stage-roadmap.md)

- integration/aura-mcp 从 7f3e10c 继续。924b263 原任务读取恢复，d584178 多版本展示和已结算日复核，dae944c 浏览器正向补报、无改善与超时。已授权推送 KusanagiKuzu/ecommerce-agent 同名分支。接手先查 git status -sb、git log -5、git ls-remote origin refs/heads/integration/aura-mcp。
- 本轮未联系 KlearData 或模型。仅允许对未来原任务的临时网络异常有限重读，默认含首次共 3 次。白款与藏蓝款授权已用完，不重新轮询、付费、换源、代批或删除标记。local-evaluations/jd-sim-v1 内密钥、原始回执、费用标记和日志只留本地。真实价格与促销未知，模型历史超时费用未核实。
- 常驻 http://127.0.0.1:18770/tasks 已更新，进程 46740，两个 PostgreSQL 容器保留，外部模型和自动采集关闭。只读 Chrome 核验一项未提案调查。审批、注入异常及补报仅在已退出的临时副本。原有 frontend/src/api/businessPlans.ts、frontend/src/components/operations/InvestigationPanel.tsx、frontend/src/components/operations/PlanPanel.tsx、scripts/qa_skills_browser.py、scripts/qa_first_use.py、tests/first_use.js 六项仍未提交。留在当前对话。
- 下一步读 TrialTasks.tsx、order_investigations.py、simulated_prices.py 和 scripts/qa_price_trial.py。优先让用户从调查自然表达修订，在浏览器从草稿发送并覆盖重复提交、拒绝、已结算日冲突人工核实、恢复后重做复盘。再推进阶段 5 优惠券与预算分账。阶段 6 尚未整体通过，真实模型与 MCP 同一业务链未复测，不邀请真人。

> 继续 AURA，沿任务中心交接推进无须手输编号的审批与异常复核，保护常驻站及费用现场。
