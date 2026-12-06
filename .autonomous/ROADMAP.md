# Autonomous Development Roadmap (原子任务队列)

> 规则：单次调度内，若上一阶段 QA、安全审查与提交推送全部通过且未触发额度/限流告警，则按 `budget.json` 的 `max_slices_per_run`（默认 3）与 `max_run_minutes`（默认 90 分钟）上限自动连续推进下一个原子切片（Status: `TODO` -> `IN_PROGRESS` -> `DONE`）；每片独立提交推送，遇额度告警或切片失败即刻停止并等待下一周期自动续跑。所有改动必须配有离线 `unittest` 测试，严禁在自动化测试中触发真实付费 KlearData API。

## Epic 1：口语商品名 / 类目名模糊消歧与「以品定类」
- [x] **E1-S1**：升级 `app/agents/mcp_tools.py` 与 `app/agents/chat_graph.py` 的类目/品牌词消歧能力：
  - 将 `MAX_DIRECTORY_CALLS` 从 2 适度放宽并在 `search_values` 未命中时支持利用 KlearData `additional_searches` 打包并行拆词（如「家用游戏机」自动拆出「游戏机」「主机」「电玩」并跨 `category_l3`/`category_l2` 探测）。
  - 编写完整离线单元测试验证多词拆解与候选汇总逻辑。
- [x] **E1-S2**：实现「以品定类（Product-to-Category）」反推兜底 + 本地数据库同义词映射表（`CategoryAlias`）：
  - 当词典未命中时调用 `search_products` 搜标题提取高频归属类目；
  - 持久化用户确认过的 `(platform, user_term) -> (field, canonical_value)`，二次查询 0 积分直命中。

## Epic 2：本店铺「财务与推广利润」核心模块
- [x] **E2-S1**：扩展 `app/db/models.py`、`app/db/session.py`（SQLite 无损迁移）与 `app/importers/tabular.py`：
  - 为 `StoreDaily` 增补可选字段：`platform`（taobao/tmall/jd/pdd/douyin）、`product_cost`、`ad_spend`、`platform_fee`、`logistics_fee`、`refund_amount`（全部金额采用 `Numeric(15, 2)`）。
  - 升级 CSV/Excel 导入器支持财务字段中英文别名与 `Decimal` 严格校验，补充单元测试。
- [x] **E2-S2**：在 `app/metrics/calculator.py` 与 `app/agents/tools.py` 新增确定性财务核算与 AI 工具：
  - 实现 `Decimal` 精确毛利、毛利率、净利、净利率、推广 ROI、ACOS、退款损耗率计算；
  - 新增 `query_profit` / `query_finance` 本地工具接入 `ChatTools` 与 `ChatGraph`，严格反幻觉（缺少成本字段时明确提示缺失而非按 0 估算），补充单元测试。

## Epic 3：KlearData 月度大盘本地快照缓存层（省积分）
- [x] **E3-S1**：新增 `McpQueryCache` 数据库表并在 `app/integrations/kleardata.py` / `app/agents/mcp_tools.py` 接入只读月度大盘缓存：
  - 对已结束自然月的 `query_metrics` 与 `search_values` 结果按 `(dataset, normalized_params_hash, data_through)` 落库复用；
  - 命中缓存时返回 `cache_hit=True` 且 0 积分直出，补充离线单测验证缓存命中与失效边界。

## Epic 4：扩展 `Stdio` MCP 传输支持（接入 `asklear-local` 补齐拼多多实时面）
- [x] **E4-S1**：升级 `app/integrations/mcp_client.py`、`app/routes/settings.py` 与 `app/db/models.py`：
  - `McpClient` 新增 `stdio` 传输模式（基于官方 `mcp.client.stdio.stdio_client`），支持在设置中配置本地命令、参数与环境变量；
  - 严格限定只读工具白名单与进程超时清理，补充离线 `stdio` 测试。

## Epic 5：解除 SQLite 硬限制，兼容 Docker `PostgreSQL 16`
- [ ] **E5-S1**：重构 `app/db/session.py` 与 `app/main.py`：
  - 兼容 `sqlite+pysqlite`（默认开发与单测）与 `postgresql+psycopg`（中型生产部署），条件化执行 SQLite 专属 `PRAGMA`/`BEGIN IMMEDIATE`；
  - 新增 `docker-compose.yml`（PostgreSQL 16 服务定义）与双后端连接工厂单测。
