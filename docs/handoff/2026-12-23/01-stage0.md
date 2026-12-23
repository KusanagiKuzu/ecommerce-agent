# 2026-12-23 · 阶段 0 网页验收与后续联测

[上一份交接](../2026-12-22/10-outcomes.md) · integration/aura-mcp · 接手基线 a787124，已批准规划 e265293。先核对当前分支、待推送历史和现场差异。

- 用户已批准[产品规划](../../design/2026-12-23/aura-plan.md)和[阶段 0–7 路线](../../design/2026-12-23/stage-roadmap.md)，结束计划模式，替代上轮“待讨论”。第一条主线为掉单调查、人工批准、模拟执行和持续复盘。真实外部市场优先，缺项显式标注模拟。阶段 6 通过后才恢复 P2 真人试用。
- 先读[阶段 0 实测与复现](../../verification/2026-12-23/stage0.md)。已修复近期经营问法未提供本地工具，隔离网页验证关注持久化与自然问答，工具名断言修正后仅离线复核。阶段 0 仍未通过。不要重发本轮模型请求或历史商品查询。
- 下一步把当前临时测试和正式库分开，确定模拟店持久化范围。核对调度、调查计划的真实运行和恢复，在同一正常网页验证按工具授权的 MCP 读取、证据来源及费用不足提示。先核现有用量与回执。未知费用时停止该工具，继续不依赖它的检查。仅列工具不能证明查到了竞品价格。不代批、不操作真实店铺。
- Docker Desktop 已启动，日常 PostgreSQL 健康，未改其数据。临时测试容器和网页已结束。旧 P01 端口 18762–18764 未接管，不重置原现场。原有本地未提交文件为 frontend/src/api/businessPlans.ts、frontend/src/components/operations/InvestigationPanel.tsx、PlanPanel.tsx、scripts/qa_skills_browser.py、scripts/qa_first_use.py、tests/first_use.js，未随本轮提交。浏览器依赖仅在本机 .venv/stage0-tools。
- 核对同步用 git status -sb、git log -4 和 git ls-remote origin refs/heads/integration/aura-mcp。当前对话较长，建议在此检查点换新对话，用户仅要求判断和提示词，未新建。

> 继续 AURA，按 AGENTS.md 和 docs/README.md 的当前交接接手，直接推进已批准的阶段 0，先补隔离持久化与同站 MCP 验收。保护旧现场和未提交修改，不重复付费请求，不提前邀请真人。
