# 2026-12-20 · 主动汇报与经营结果通知

[上一份交接](02-task-center.md) · feat/ad-review-evaluation · 基线 62be541 · 接口 39c42a9 · 助手 555ab3f · 前端 b629f24

[经营汇报](../../design/2026-12-20/business-reports.md)从成功复查事件读取结果，按事件版本保存发起人的已阅记录。铃铛、主动提醒和助手均已接入。历史结果初始未读。仅站内通知，页面关闭期间保留未读。没有外部投递或真实店铺操作。

[验收](../../verification/2026-12-20/business-reports.md)覆盖离线 235 项、临时 PostgreSQL 43 项、真实 DeepSeek 规划及实时网页。模拟站、数据库和测试均已结束，无待提交业务代码，无需重复付费。未做大规模轮询压测。

建议下一步继续当前模块，补齐需要人工介入的提醒。先看 app/services/business_plans.py、app/services/business_reports.py 和 frontend/src/components/layout/ReportBell.tsx。按单次阻塞事件去重，解决后不再催办，撤权后不可见。保持结果已阅和待办解决独立。可在当前对话继续，切换时使用下文。

> 继续 AURA，读当前交接。把广告调查的待选范围、授权失效和连续执行失败接入主动提醒，提示具体原因和可执行入口。验证重复领取、恢复、撤权和多轮复查，使用模拟数据实测页面并提交开发分支。
