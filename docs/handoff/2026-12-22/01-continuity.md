# 2026-12-22 · 主动接续规则

[上一份交接](../2026-12-21/07-domestic-live.md) · integration/aura-mcp · 基线 6fd52bf，接手时工作区干净。

用户选择留在本对话，本轮只改进[交接规则](../README.md)。不新建对话，不在本次阶段边界重复询问。工作区上层入口仅在原机保存，仓库内规则可独立使用。用 python scripts/check_docs.py 和 git diff --check 验证文档，接手时用 git status -sb 和 git log -1 核实同步情况。

业务进度沿用[国内联测记录](../../verification/2026-12-21/domestic-live.md)。本轮未运行应用或外部查询，没有新增待接管任务。服务状态需另查，保留已有会话，勿重复购买京东样本。收到继续开发指令后，按[回执计划](../../design/2026-12-21/assistant-receipts.md)先用离线替身验证普通和流式回答均不能在没有回执时声称已提交。

> 继续 AURA，按导航核对现场，复用已有样本，从 P0 执行回执的离线回归开始。
