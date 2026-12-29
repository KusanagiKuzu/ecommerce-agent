# 第 27 轮 · 工作台对话和方案接入知识库

[上一份交接](26-hybrid-rag.md) 的第一阶段已在 feat/v2-ui-motion 的 73dc80e。本轮接续主机重启前的改动，推进路线图 C2。Antigravity 独立负责 tests/ 和回归，不动前端及右侧模块执行区。

## 当前现场

本地修改 app/routes/workbench.py、app/services 下的 workbench.py 和 workbench_kb.py、data/knowledge/system/aura_modules_and_rules.md，新增同一服务目录下的 workbench_prompts.py、workbench_brief.py 和 workbench_reply.py，以及本交接和导航。Git 无权创建 .git/index.lock，未暂存、未提交、未推送。无后台任务。

对话和方案共用一次按用户检索、最近六轮历史和中文回复清洗。仅显式方案模式按需先整理需求，失败退回单次编排。店铺查询对传入的店铺范围取交集，自定义模块从用户已有定义恢复权限和模板。历史来自请求，不另行持久化。

## 验证与接续

仓库虚拟环境无法加载 pydantic_core，改用 Python 3.12 和临时目录 aura24-hFfh7w/deps。设置 DATABASE_URL=sqlite:///:memory:、RAG_EMBEDDING_PROVIDER=disabled，用 python -B 检查导入和语法。内存 SQLite 同步内置知识后，十个新手问法都命中目标章节。模拟模型核对历史关键词、单次检索、追问、异常降级、表格清理、店铺范围及自定义模块权限通过。与基线比较语法树，workbench.py 仅改指定四个函数。未跑仓库测试、前端、真实模型或正式库。

下一步留在当前对话核对 Antigravity 回归结果，重点查看旧调用兼容和复杂追问，不重放付费请求。手动接续可说「继续 AURA，先读第 27 轮交接，保留未提交改动，核对工作台第二阶段独立回归结果」。
