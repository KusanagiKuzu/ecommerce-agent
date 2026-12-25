# 2026-12-25 · 首位真人样本已停放，待确认

[上一份交接](05-stage7-web.md) · [参与者卡片](../../verification/2026-12-25/jd-participant.html) · [主持记录空表](../../verification/2026-12-25/jd-first-session.md) · [启动与判定](../../verification/2026-12-25/jd-p2.md)

- integration/aura-mcp，产品基线 da635d4，本轮只提交测试材料与交接。核对 git status -sb、git log -4 和 git ls-remote origin refs/heads/integration/aura-mcp。真人仍为 0/5，未选人、未邀请、未获启用确认。
- first01 是首位新参与者专用代号。已离线执行 new --check 和另进程 resume --check。均为 1 调查、0 方案。只读核验 36 款、180 日共 6,480 行，模拟日 2026-12-24，0 用户消息、0 实验、0 启用 MCP，3 条历史候选及 2 条历史查询记录。无本场限额或调用记录。独立容器 aura-jd-p2-first01 已正常停止，未运行网页、未请求模型或 KlearData。应用及 p2-static 使用既有版本，独立数据库、凭据和会话，全局费用表共用以防重发。勿重建样本或覆盖静态资源。
- 仅本机 local-evaluations/p2-materials/participant/AURA.pdf 给参与者看，first01-observation.md 留主持人。Chrome 离线检查 320、390、1440 无横向溢出，A4 单页。无录屏，无真实店铺信息。卡片不披露答案、编号和操作路径。填写后勿提交。
- 建议首场合计 8 次 Flash 分类，首次与返回共用。参考前轮 4 次的用量，按[官方价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)区分高峰与空闲，实际按回执计费。每次输出至多 128 tokens，次数上限不等于人民币硬上限。建议未批准。下一步等待负责人明确启用与额度、参与者知情同意，外发还需具体对象和发送授权。不能自行开场。
- 获准后使用 scripts/jd_first_use.py first01 resume，限次参数见[受限模式](../../verification/2026-12-25/jd-ai.md)。严禁再 new、提前推进或代批。首次和返回不更换样本。遇费用异常立即暂停。ai01 保留 STOP，原账本、密钥、发送标记和下载报表全部保留，不重复任何历史付费请求，不调用 KlearData，不换源。
- 常驻 18770 PID 13240、原库、dry01、ai01 未改动。原 frontend/src/api/businessPlans.ts、frontend/src/components/operations/InvestigationPanel.tsx、frontend/src/components/operations/PlanPanel.tsx、scripts/qa_skills_browser.py 修改与未跟踪 scripts/qa_first_use.py、tests/first_use.js 保留。默认本对话继续。

> 继续 AURA，核对首位真人测试的交接和授权。first01 已停放，确认前不启用，不外发邀请，不重发付费请求，不调用 KlearData。
