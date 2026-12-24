# 2026-12-24 · 恢复京东模拟店与跨日跟进

[上一份交接](../2026-12-23/02-jd-site.md) · [验收记录和命令](../../verification/2026-12-24/jd-recovery.md) · [阶段路线](../../design/2026-12-23/stage-roadmap.md)

- integration/aura-mcp。用户已明确授权推送至 KusanagiKuzu/ecommerce-agent 的同名分支，上一份交接中的发布阻塞已解除。远端基线 ed60458，本轮 725bea5 保护原报价及任务引用，b713356 验证同站失败回执，e7f473c 接续原调查。以 git status -sb、git log -5 和 git ls-remote origin refs/heads/integration/aura-mcp 核对最终同步。
- 阶段 0 部分通过。真实模型仅使用虚构问题选工具，真实 MCP 只读核对用量，内部回执在本地解释。京东单品详情已提交一次，报价变更未启动、未结算。该次授权已用完。禁止重试、换源、代批、重发此前超时问题或运行 --live。保留 local-evaluations/jd-sim-v1 下的密钥、样本和发送标记，仅限本机。
- Docker Desktop、日常 PostgreSQL 和隔离容器 aura-jd-sim-v1 已恢复。隔离库本次映射 127.0.0.1:42929，重启可能改变。scripts/jd_site.py 常驻 http://127.0.0.1:18770/assistant ，先查容器与 HTTP，勿重复启动。无需另启 Vite。外部调用关闭，定时巡检开启。无头浏览器已退出，未接管 P01。
- 原有六项仍只在本机，保留 frontend/src/api/businessPlans.ts、frontend/src/components/operations/InvestigationPanel.tsx、frontend/src/components/operations/PlanPanel.tsx、scripts/qa_skills_browser.py、scripts/qa_first_use.py 和 tests/first_use.js。
- 阶段 1–2 已验证追加一天、两会话各一次通知和原案追问。接下来先读 app/services/order_investigations.py、simulated_store.py 与 app/routes/competitors.py。补无告警时从明确指令建案、加速副本决策暂停及阶段 3 的候选关联和人工确认。验收同店同款、撤权隐藏、缺价明确、模拟证据单列，避免自动联网。阶段 4 仍需按生效日验证批准、模拟执行和复盘。阶段 6 通过前不邀请真人。当前未新建对话。

> 继续 AURA，按当前交接只读核对现场，保留原案和付费标记，完善主动调查和竞品证据，禁止重发或换源。
