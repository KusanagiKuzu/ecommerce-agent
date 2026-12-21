# 2026-12-21 · 人工反馈与广告判断复核

[上一份交接](03-context.md) · feat/ad-review-evaluation · 基线 460bfe4，接手时工作区干净。

用户认可执行过程可见，要求检查文档并提供后续测试。已更新导航、练习站入口、[路线图](../../aura_agent_roadmap.md) A4b 后续项及[人工验收表](../../verification/2026-12-21/ad-feedback.md)。依据截图和模拟样本手算，发现模型把单笔成本变化说反。尚未修改回答逻辑。

验证用 python scripts/check_docs.py 和 git diff --check。只读确认本机 18498 在监听，匿名状态请求需认证。未重跑模型、页面操作或应用回归。用户自行操作练习站，截图中 #1 已待批，#2 过期，#3 连续失败。当前进度可能已变，禁止重复创建、代批、重试、重启或重发付费请求。站点自动退出后临时数据可能丢失。

本轮仅上述文档和本交接，提交及远端状态用 git status -sb、git log -1 和 git ls-remote origin refs/heads/feat/ad-review-evaluation 核对。运行现场不随 Git 同步。

建议留在当前对话跟进反馈。若继续开发，先读 app/agents/plan_chat.py、app/agents/chat_graph.py 和 app/metrics，离线复现表中反例。通过条件是两种比率方向正确、缺分母明确提示、无证据不归因、无审批不执行。缺数恢复仍待开发。

> 继续 AURA，先核对当前交接和用户反馈，保留练习站现场，从广告判断反例做离线回归。
