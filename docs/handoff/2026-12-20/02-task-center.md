# 2026-12-20 · 统一经营任务中心

[上一份交接](01-review-rounds.md) · feat/ad-review-evaluation · 基线 727156d · 接口 6a42317 · 助手 4b11cc1 · 前端 6ded5b3

[经营任务中心](../../design/2026-12-20/task-center.md)已接入导航、助手和原调查详情。仅显示本人发起且仍有权限的广告计划。[验收](../../verification/2026-12-20/task-center.md)覆盖离线 228 项、PostgreSQL 38 项、真实 DeepSeek 规划和双店铺网页。无需重复付费。临时站点、数据库和测试均已结束，无待提交业务代码。

建议进入结果通知模块时换对话。当前复查完成只显示状态，用户还无法区分新结果和已读结果。先读 app/services/task_center.py、app/services/business_plans.py 和 frontend/src/pages/TaskCenterPage.tsx。按发起人和复查版本记录阅读状态，避免列表刷新自动标记、跨成员泄露和旧版本误读。

> 继续 AURA，读当前交接和任务中心验收。为经营任务中心增加复查结果的未读提示和明确已阅操作，保证跨进程恢复、多轮复查、撤权、并发更新和人工结案相互独立。用模拟数据实测后提交开发分支。
