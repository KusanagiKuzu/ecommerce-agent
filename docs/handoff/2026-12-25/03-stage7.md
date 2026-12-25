# 2026-12-25 · 阶段 7 首次使用准备

[上一份交接](02-stage6.md) · [现场、启动方法与空白评分表](../../verification/2026-12-25/jd-p2.md) · [目标卡](../../verification/2026-12-25/jd-goal.md) · [批准路线](../../design/2026-12-23/stage-roadmap.md)

- integration/aura-mcp 基线 aead606，fdfe927 经营汇报与预算回执，3cdd7ab 独立样本与浏览器回归均已推送 KusanagiKuzu/ecommerce-agent。文档与本交接同次提交。接手先核 git status -sb、git log -4 和 git ls-remote origin refs/heads/integration/aura-mcp。
- 正常登录 /assistant 可发现模拟店主汇报，追问后可到经营任务中心打开带版本的审批草稿。347 项门禁、独立前端构建、Chrome 三种宽度与隔离样本跨进程核验见上。常驻进程未加载新代码。
- **真人 0/5，未发邀请。** 仅完成离线准备。接下来先核清旧超时账单、确认本场额度与限次，按授权准备真实 AI 与接口的受限环境。现有 jd_first_use.py 强制离线，不能当作真实 AI 验收。历史市场回执只读，真实价格与促销未核实。具体对象及发送需负责人确认。保留失败记录，旧人重试单列。至少 4/5 独立完成、5/5 预算判断正确、零越权和误报。
- 禁止重跑 field limited、once、live，禁止重复 KlearData、重发历史付费请求、换源或代批。保留 local-evaluations/jd-sim-v1 全部回执、密钥、费用日志及 .sent。未发起新付费调用。
- 常驻 18770 仍为 PID 13240，原两库在运行。新增本机 aura-jd-p2-dry01 独立容器保留，模拟日 2026-12-24，1 调查、0 方案。没有彩排网页进程。只用 dry01 resume 恢复内部样本，换人另建，勿改原站。独立静态目录 p2-static、样本密钥及门禁日志仅本机。
- 原有 frontend/src/api/businessPlans.ts、frontend/src/components/operations/InvestigationPanel.tsx、frontend/src/components/operations/PlanPanel.tsx、scripts/qa_skills_browser.py 修改及 scripts/qa_first_use.py、tests/first_use.js 未跟踪继续保留，未提交。默认原对话继续。

> 继续 AURA，按当前交接核对 Git 与服务，接续阶段 7 真人测试准备。保留测试站和费用标记，未核清费用不发付费请求，不调用 KlearData，不自行邀请。
