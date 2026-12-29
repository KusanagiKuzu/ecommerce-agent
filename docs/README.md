# AURA 团队文档导航

**当前交接**　[第 27 轮 · 工作台对话和方案接入知识库](handoff/2026-12-29/27-workbench-compose.md)

[主持人匿名状态监控](verification/2026-12-25/jd-monitoring.md)

[参与者卡片](verification/2026-12-25/jd-participant.html) · [首场主持记录](verification/2026-12-25/jd-first-session.md)

[真实分类网页实测与账单复核](verification/2026-12-25/jd-ai-web.md)

[超时时段对账与限次说明](verification/2026-12-25/jd-ai.md)

[首次使用主持手册与内部彩排](verification/2026-12-25/jd-p2.md) · [参与者目标卡](verification/2026-12-25/jd-goal.md)

[京东请求诊断、人工接管和试价补报](verification/2026-12-24/jd-review.md)

[京东详情实查与监测验证](verification/2026-12-24/jd-monitor.md)

[真实搜索、关注关联与负向复盘](verification/2026-12-24/jd-market.md)

[模型问答与模拟审批复盘](verification/2026-12-24/cup-trial.md)

[同站回执与跨日验证](verification/2026-12-24/jd-recovery.md)

[已批准产品规划](design/2026-12-23/aura-plan.md) · [阶段 0–7 开发与验收](design/2026-12-23/stage-roadmap.md) · [阶段 0 实测](verification/2026-12-23/stage0.md) · [模拟店与同站复测](verification/2026-12-23/jd-site.md)

[什么时候换对话、如何接手](handoff/README.md)

**执行进度**　[路线图与 A/B/C 清单](aura_agent_roadmap.md) · [项目约定](../AGENTS.md)

## 按任务找资料

[两份视频与首次试用复盘](research/2026-12-22/operating-outcomes.md) · [P01 现场记录](verification/2026-12-22/first-use.md)

广告调查验收依据见[执行回执与新手验收计划](design/2026-12-21/assistant-receipts.md)及[聊天与后台复核](verification/2026-12-21/assistant-receipts.md)。

| 要解决的问题 | 优先阅读 | 再核对 |
|---|---|---|
| 国内商品数据接入与测试 | [真实联测及复用案例](verification/2026-12-21/domestic-live.md) | [配置与历史回放](verification/2026-12-21/domestic-mcp.md) · [合并取舍](decisions/2026-12-21/domestic-mcp.md) |
| 产品要交付什么 | [01 产品需求](design/2026-12-18/01-product.md) | [视频时间线](video_reference_notes.md) |
| 哪些能力保留或重构 | [02 总体架构](design/2026-12-18/02-architecture.md) | [架构评审](architecture_review_2026-12-18.md) |
| 数据隔离、迁移、任务恢复 | [03 数据实体](design/2026-12-18/03-data.md) | [模型](../app/db/models.py) |
| 调查授权、入口与 MCP 测试 | [07 调查存档](design/2026-12-18/07-investigations.md) | [页面与接口实测](verification/2026-12-18/investigations.md) |
| 跨进程续跑与计划工具 | [持久任务设计](design/2026-12-19/durable-plans.md) | [双库、页面及真实模型链路](verification/2026-12-19/durable-plans.md) · [早期模型评测](verification/2026-12-19/live-ad-review.md) |
| 广告范围与延长观察 | [范围、授权和轮次](design/2026-12-20/review-rounds.md) | [7 天至 14 天实测](verification/2026-12-20/review-rounds.md) |
| 经营任务中心 | [任务列表、待办和权限](design/2026-12-20/task-center.md) | [双店铺、双库和网页实测](verification/2026-12-20/task-center.md) |
| 主动汇报与结果通知 | [复查事件和阅读回执](design/2026-12-20/business-reports.md) | [真实规划、网页和双库验证](verification/2026-12-20/business-reports.md) |
| 人工介入与异常恢复 | [提醒条件和审批续期](design/2026-12-21/interventions.md) | [网页复现和恢复验收](verification/2026-12-21/interventions.md) |
| 真实模型与模拟经营 | [从待审批继续测试与核对数字](verification/2026-12-21/ad-feedback.md) | [启动练习站与执行记录](verification/2026-12-21/live-demo.md) |
| 广告日报导入与修订 | [模拟契约](design/2026-12-19/ad-reports.md) | [双库与页面验证](verification/2026-12-19/ad-reports.md) |
| Agent Loop 如何逐步用工具 | [04 智能体与技能](design/2026-12-18/04-agent-loop.md) | [技能验收](skill_scenarios.md) · [审批验收](approval_scenarios.md) |
| 本轮开发与测试顺序 | [05 重构计划](design/2026-12-18/05-delivery.md) | [验证记录](verification/2026-12-18/baseline.md) |
| 前端设计、原型、可用性 | [06 界面设计](design/2026-12-18/06-frontend.md) | [样式变量](../frontend/src/index.css) |
| 查行业案例和来源 | [研究目录](research/README.md) | [固定版本资源与技能索引](../references/README.md) |

## 维护方式

- 新材料用 `用途/YYYY-MM-DD/主题.md`，日期采用上海本地日期。同日多次交接用 01、02 顺序编号。design 存设计，research 存调研，decisions 存取舍，verification 存实测，handoff 存接力信息。保留原路径的历史文档由索引分类。
- [决策记录](decisions/2026-12-18/001-documentation.md)解释当前约定。设计标注草案、采用或已替代。改变方向时新建决策，链接旧稿与替代稿，同步本页对应入口。按主题选最新有效版本，不能仅按文件时间判定。
- 交接按[模板](handoff/template.md)写入。换班时更新本页顶部唯一当前交接链接，新交接链接前一份。路线图维护勾选状态，实测结果归验证目录，避免多处复制进度。
- 检索示例：在仓库根执行 `rg -n "审批|幂等" docs/design docs/decisions`，再定位代码和测试。资料冲突时用当前代码与可复现实验说明现状，设计表达预期，差异写入交接。
