# 2026-12-21 · 人工介入提醒与恢复

[上一份交接](../2026-12-20/03-business-reports.md) · feat/ad-review-evaluation · 基线 b80d92b · 接口 365880a · 助手 18d3044 · 前端 7c9d374

[介入提醒](../../design/2026-12-21/interventions.md)接入全局铃铛、助手和调查详情。范围选择、过期重批、连续失败和权限阻断按当前事件显示，已阅独立。[实测](../../verification/2026-12-21/interventions.md)覆盖 244 项离线测试、50 项 PostgreSQL、DeepSeek 和网页。所有临时服务、数据库和测试已结束，无待提交业务代码，无需重复付费。

建议继续当前对话处理缺数恢复。复测中两条任务恢复后均因缺少日报等待次日复查。先读 app/services/plan_evidence.py、app/services/business_plans.py 和 app/routes/ad_reports.py。区分缺失日期与归因窗口未满，支持补数后在有效授权内提前复查。避免重复领取，不能跨账户触发或绕过审批。

> 继续 AURA，读最新交接，开发广告调查的缺数提示与补齐后恢复。用模拟日报实测缺日、迟到修订、归因未成熟和撤权，核对网页与双库后提交 GitHub。
