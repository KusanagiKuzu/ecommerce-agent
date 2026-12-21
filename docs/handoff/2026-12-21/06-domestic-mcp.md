# 2026-12-21 · 国内 MCP 集成与历史回放

[上一份交接](05-receipts.md) · integration/aura-mcp · 从干净的 833c85b 切出。合并 87b43e0，第二父提交 c501469。回放脚本 deb1650。原分支未改，接手时先用 git status -sb、git log -3 和 git ls-remote origin refs/heads/integration/aura-mcp 核对同步。

用户优先国内店铺。已按[取舍](../../decisions/2026-12-21/domestic-mcp.md)合入部分能力，不要重复合并。qa_gate.py --timeout 240 编译及 259 项通过。单独新增回放单测 1 项通过。[本地历史回放](../../verification/2026-12-21/domestic-mcp.md)三平台 28 条通过。未做真实外部服务或页面测试。

用户已启动 Docker，本机日常 PostgreSQL 的两条连接均启用。保留现状，用户自行管理凭据。勿重置配置、导出数据或擅自调用付费服务。临时练习站独立，原 18498 由用户测试，可能自动过期，不要重启、代批或重提调查。没有待续的外部查询。

下一步继续[回执 P0](../../design/2026-12-21/assistant-receipts.md)，同时为国内回放设计按权限隔离的样本。要求无回执不报成功，回放未命中不联网。若跨模块可新开对话，当前验收已落盘。

> 继续 AURA，核对 integration/aura-mcp 当前交接，保留日常站与练习站，先做离线回执回归和国内市场样本隔离。
