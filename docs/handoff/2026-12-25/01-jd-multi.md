# 2026-12-25 · 多款调查与库存证据

[上一份交接](../2026-12-24/09-jd-dialogue.md) · [验证记录](../../verification/2026-12-25/jd-multi.md) · [批准路线](../../design/2026-12-23/stage-roadmap.md)

- integration/aura-mcp 基线 2437877，f6e19df 多款建案、只读澄清及任务展示，e5eed90 Chrome 回归。用户授权推送 KusanagiKuzu/ecommerce-agent 同名分支。接手核对 git status -sb、git log -5、git ls-remote origin refs/heads/integration/aura-mcp，以实际远端为准。
- 多案可用款式、容量、颜色收窄，跨日及撤权复验。只读上下文不能代替操作对象和审批。试价仅限通勤 500ml 黑。阶段 5 已做库存证据对照，尚无独立模型角色收益结论。阶段 6 的受控分支通过，整体自由交互未通过验收，暂不邀请真人。
- 先读 app/services/jd_dialogue.py、order_investigations.py、jd_experience.py 和 scripts/qa_price_trial.py。下一步离线验证多案下从非试价款回到已批准案，跨日、断线、撤权及修订后，建议和经验只引用当前授权商品。检查模型返回期间调查范围改变能否安全停止。补足阶段 6 跨场景自由交互矩阵。需要新付费测试时先核对额度和授权。
- 本轮未发 KlearData 或真实模型请求。禁止重跑 once、live、旧详情或旧超时请求，不换源、不代批。真实京东价格及促销未核实，模拟字段须明示。保留 local-evaluations/jd-sim-v1 全部费用标记、日志、历史回执和 keys.json，不提交。旧模型超时费用未核清。
- 已恢复 Docker 和两个数据库，scripts/jd_site.py 进程 18304 在 http://127.0.0.1:18770/tasks 提供常驻服务，外部采集与模型关闭。Chrome 只读确认一项调查、零版本、零经验。临时测试已退出。重开先查端口与容器，不重复启动或清库。
- 原有未提交 frontend/src/api/businessPlans.ts、frontend/src/components/operations/InvestigationPanel.tsx、frontend/src/components/operations/PlanPanel.tsx、scripts/qa_skills_browser.py、scripts/qa_first_use.py、tests/first_use.js 均保留。用户考虑阶段结束换对话，未明确要求新建，默认留在原对话。

> 继续 AURA，按当前交接推进多案跨日、撤权与经验复用验收，保留现场和全部费用标记。
