# 2026-12-24 · 详情回执与竞品复盘

[上一份交接](03-jd-market.md) · [实查与复测](../../verification/2026-12-24/jd-monitor.md) · [阶段路线](../../design/2026-12-23/stage-roadmap.md)

- integration/aura-mcp 基线 38eb1a4。db58b7d 处理终态失败，18ea67d 增加已关联快照监测和两个详情回执，4028b75 修复快速追问的旧历史覆盖。授权目的地 KusanagiKuzu/ecommerce-agent 同名分支。用 git status -sb、git log -5、git ls-remote origin refs/heads/integration/aura-mcp 核对。
- 两笔独立批准已用完。白款报价变更未启动，藏蓝款单次限额直查执行失败，均未结算或预留。禁止重提、轮询、换源或自动批准新报价。旧授权不复用。保留 local-evaluations/jd-sim-v1 的 white500、navy500、cups500 等全部标记及回执，仅本机使用。真实商品价格与促销仍未知，旧模型超时最终计费未核清。
- 常驻 http://127.0.0.1:18770/assistant、隔离 PostgreSQL 和日常库已保留。常驻站仅查看候选，未替用户关联或批准，外部模型和自动采集关闭。临时副本和无头 Chrome 已退出。已通过 313 项离线测试、前端类型检查与构建、窄屏延迟复测。原有 frontend/src/api/businessPlans.ts、frontend/src/components/operations/InvestigationPanel.tsx、frontend/src/components/operations/PlanPanel.tsx、scripts/qa_skills_browser.py、scripts/qa_first_use.py、tests/first_use.js 均未提交。
- 后续先读 app/services/jd_monitor.py、jd_market.py、simulated_prices.py、app/routes/competitors.py。先完善采集失败后的人工接管、可比规格及促销条件验证、试价缺报回填与多版本复盘。新实查需独立目标和授权，优先使用供应商故障说明或本机合法样本，不从缺价推断无优惠。阶段 0 真实详情缺口仍在，阶段 6 通过前不邀请真人。未切换对话。

> 继续 AURA，按当前交接保护本机现场和授权标记。两笔京东详情已停止，先做监测异常接管与复盘，不重发或换源。
