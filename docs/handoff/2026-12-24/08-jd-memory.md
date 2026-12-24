# 2026-12-24 · 经营经验与同案联测

[上一份交接](07-jd-actions.md) · [实测与命令](../../verification/2026-12-24/jd-memory.md) · [批准路线](../../design/2026-12-23/stage-roadmap.md)

- integration/aura-mcp 从 85692a5 继续，96a39ea 经验管理与同款提醒，9ab0153 联测和离线核对。用户授权推送 KusanagiKuzu/ecommerce-agent 同名分支。接手核对 git status -sb、git log -5 及 git ls-remote origin refs/heads/integration/aura-mcp。
- 本次新题已用完两次模型调用，实际 331 和 405 tokens。KlearData 免费 get_usage 一次，日扣 3、预留 0。未重发旧任务。不再运行 live，不删除或覆盖 local-evaluations/jd-sim-v1 下 trial-evidence.sent、trial-evidence.log 及其他费用文件。白款和藏蓝款不再轮询、换源或重发。真实价格和促销未知，旧超时费用仍未核清。密钥、原始数据与日志不提交。
- Chrome 同案工具选择及生成成功，原回答因果推理存在问题。已限制复盘展示为原单事实和证据边界，原回答离线回放通过。常驻 http://127.0.0.1:18770/tasks 进程 14020，数据库运行，模型和自动采集关闭，1 项调查无提案。临时站已退出。原有 frontend/src/api/businessPlans.ts、frontend/src/components/operations/InvestigationPanel.tsx、frontend/src/components/operations/PlanPanel.tsx、scripts/qa_skills_browser.py、scripts/qa_first_use.py、tests/first_use.js 六项未提交，留在当前对话。
- 优先读 jd_experience.py、order_investigations.py、qa_trial_evidence.py。下一步在同一隔离环境验证无固定提示下的多轮路由，先离线压测错归因、撤权与重复审批。继续完善券与广告结算修订，以及阶段 5 协作角色证据比较。阶段 6 整体未通过，不邀请真人。

> 继续 AURA，沿经验与同案联测交接推进自然交互和证据链验收，保留常驻站与全部费用标记。
