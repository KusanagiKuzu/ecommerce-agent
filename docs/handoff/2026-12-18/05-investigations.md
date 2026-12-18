# 2026-12-18 · 经营调查存档

[上一份交接](04-history.md) · feat/ad-review-evaluation · 功能至 b005a39

M5 首期已实现[人工调查与归属核对](../../design/2026-12-18/07-investigations.md)，[验收记录](../../verification/2026-12-18/investigations.md)含浏览器和 MCP 双向验证。复现用 `.venv/Scripts/python.exe scripts/smoke_investigations.py`。测试服务已停，无待处理的外部操作和功能修改。手工测试库在本机忽略目录，无需复用。

调查授权仅覆盖新增接口。旧数据缺外部店铺 ID，同平台同名无法自动识别。未授权真实业务库迁移，PostgreSQL 并发仍需独立环境验证。A4b 真实模型评估仍待授权环境。

建议切换到[计划](../../design/2026-12-18/05-delivery.md)的 M2 报表契约，后续再接任务租约、到期复查和协作。下一步先核对 B1、B2，缺少真实样本时采用模拟契约。复现开场白如下。

> 继续 AURA，先读当前交接和路线图，推进 M2 的首类广告报表契约。用模拟数据验证不同账户和归因窗口隔离，重复导入不翻倍，修订可追溯。
