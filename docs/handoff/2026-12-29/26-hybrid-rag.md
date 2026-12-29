# 第 26 轮 · 混合检索与知识库隔离

[上一份交接](../2026-12-28/25-workbench-mcp.md) 的内容已在当前分支 feat/v2-ui-motion，基线 42fe717。本轮接续重启前四个文件，按用户新要求推进路线图 C2 相关的第一阶段。Antigravity 独立负责 tests/ 和回归。不要修改前端或 app/services/workbench.py 的右侧执行模块。

## 当前现场

- 本地改动涉及 app/db 下的 models、session，app/env.py、app/main.py、app/rag 下的配置与检索实现、app/routes 下的 rag 和 workbench、app/agents/chat_graph.py、app/services/workbench_kb.py、data/knowledge 下三份中文资料及本交接和导航。Git 无法创建 .git/index.lock，未暂存、未提交、未推送。无后台任务。
- 普通聊天和工作台路由传入用户名，原调用默认只查用户空间。知识库列表和搜索加 include_builtin=true 才包含内置资料。旧文档没有可验证的用户名，保留空归属，不自动分给任何账号。工作台对话检索入口已准备，尚未注入提示词。
- 启动同步按来源和摘要更新，向量失败保留关键词。显式本地模型优先，否则可用 RAG_EMBEDDING_API_KEY 或 QWEN_API_KEY，RAG_EMBEDDING_PROVIDER=disabled 可关闭。启用云端时查询及新索引正文会发往配置的服务。部署需包含 data/knowledge。

## 验证与接续

仓库虚拟环境的 NumPy 动态库加载被拒，使用 Python 3.12 和上轮临时依赖。语法、导入、内存 SQLite 旧表两次迁移、应用启动、只读保护、模拟 HTTP 分批与缓存、异常返回、熔断降级、内存 Qdrant 同名隔离、融合去重、重复同步零新增向量调用和六个关键词样例通过。未跑仓库测试、真实云端、正式 PostgreSQL 或前端。禁止为复核重放付费采集。

下一步先对照 Antigravity 的独立结果检查接口兼容性。在隔离库设置 DATABASE_URL=sqlite:///:memory:、RAG_EMBEDDING_PROVIDER=disabled，启动应用生命周期后核对默认列表为空、显式包含内置时三份可见。向量验证应使用内存库和模拟响应。第二阶段再从 app/services/workbench_kb.py 接入对话，避免改变右侧执行路径。

本轮尚待独立回归，可留在当前对话核对结果。手动接续可说「继续 AURA，先读第 26 轮交接，复核混合检索第一阶段的独立验收结果，保留未提交现场」。
