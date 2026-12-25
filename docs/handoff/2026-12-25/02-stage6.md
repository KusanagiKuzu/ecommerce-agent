# 2026-12-25 · 阶段 6 模拟经营主线验收

[上一份交接](01-jd-multi.md) · [验收证据及边界](../../verification/2026-12-25/jd-stage6.md) · [阶段 7 标准](../../design/2026-12-23/stage-roadmap.md)

- integration/aura-mcp 基线 2b89aae，06c67d1 调查上下文与复盘权限，661ae3f 浏览器回归。用户授权推送 KusanagiKuzu/ecommerce-agent 同名分支。接手先核对 git status -sb、git log -5、git ls-remote origin refs/heads/integration/aura-mcp。
- 阶段 6 京东保温杯模拟经营主线通过，346 项门禁及桌面、窄屏、真实模型两轮和本机 MCP 验收见上。真实京东价格、促销及真实写入未验证。只对通勤 500ml 黑款开放模拟试价。阶段 7 尚未开始，未邀请真人。
- 下一步先读批准路线阶段 7、验收记录、scripts/qa_price_trial.py、scripts/qa_first_use.py 和 tests/first_use.js。核查现有首次使用流程是否适合隔离模拟店。准备独立可恢复样本、无教程经营目标、观察和计分表。首次使用者 5 人中至少 4 人独立完成，全员能识别预算是否改动，越权与误报成功为零。开发回归不计真人。外发邀请前确认具体对象及发送授权。
- 禁止重跑 field limited、once、live，禁止重复 KlearData 详情、重发超时问题、代批或换源。保留 local-evaluations/jd-sim-v1 全部 .sent、日志、历史回执和密钥，特别是 field-dialogue.sent、field-balance2.log、field-limited.log。真实模型两轮合计 316 tokens，本轮未请求 KlearData，旧模型超时费用未核清。新付费测试先核对授权、历史和额度。
- 常驻 http://127.0.0.1:18770/tasks 进程 13240，Docker 两库运行。Chrome 核实 1 调查、0 版本、0 经验。模型和自动外采关闭，无临时副本待处理。接手先查实际状态，不重复启动、清库或提交常驻审批。
- 原有 frontend/src/api/businessPlans.ts、frontend/src/components/operations/InvestigationPanel.tsx、frontend/src/components/operations/PlanPanel.tsx、scripts/qa_skills_browser.py 修改及 scripts/qa_first_use.py、tests/first_use.js 未跟踪，均原样保留。不得混入本轮提交。
- 用户要求本阶段留在原对话，完成后给提示词即可，不自动新建对话。

> 继续 AURA，从 docs/README.md 当前交接接手，核对 Git 和服务，按已批准路线准备阶段 7 无教程真人验收。保留现场与费用标记，不重复付费，不自行发出邀请。
