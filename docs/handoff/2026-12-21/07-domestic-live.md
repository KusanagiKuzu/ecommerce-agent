# 2026-12-21 · 国内实测与样本复用

[上一份交接](06-domestic-mcp.md) · integration/aura-mcp · 从干净基线 3bb0599 继续，代码 0f715a9。

用户明确授权原机持续使用 Docker、本机正式 PostgreSQL、浏览器和既有额度内的真实服务，已更新 [AGENTS.md](../../../AGENTS.md)。优先国内店铺，复用查询结果。此授权更新前一份关于实时测试的说明，未授权充值、真实店铺写入或代批。

[联测记录与案例](../../verification/2026-12-21/domestic-live.md)对应路线图国内实测项。修复商品预询价。qa_gate.py --timeout 240 编译和 262 项通过。真实京东候选已取、已扣 3 积分，模型调用 230 Tokens，离线复验通过。余额未知，不重复购买。未验证 Apify 采集、网页全链路或回放权限隔离。

本轮无待领取外部任务。保留用户日常站和 Docker，旧练习站会自动过期，接手时只读确认。原始快照和回执仅在本机，代码与文档以 git status -sb、git log -2 和 git ls-remote origin refs/heads/integration/aura-mcp 核实。切勿上传样本。

可继续当前问题，也可在切换模块时新开。下一步先按[回执计划](../../design/2026-12-21/assistant-receipts.md)离线验证无工具不能报已提交，之后用已有样本接入有权限边界的网页回放，缺样本不得发起付费请求。

> 继续 AURA，先核对当前交接与 AGENTS.md，复用京东快照，从 P0 执行回执和网页回放隔离开始。
