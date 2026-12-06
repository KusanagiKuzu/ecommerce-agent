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
- [x] **E5-S1**：重构 `app/db/session.py` 与 `app/main.py`：
  - 兼容 `sqlite+pysqlite`（默认开发与单测）与 `postgresql+psycopg`（中型生产部署），条件化执行 SQLite 专属 `PRAGMA`/`BEGIN IMMEDIATE`；
  - 新增 `docker-compose.yml`（PostgreSQL 16 服务定义）与双后端连接工厂单测。

---

# Phase 2：商用级界面美化、AI 助手交互控制与电商业务深化

> 约束：前端保持原生 HTML/CSS/JS（`app/static/`，不引入 Node/npm 构建链），严格防范 XSS（Markdown/富文本渲染必须转义或白名单过滤），所有新增接口与核心逻辑必须配有离线 `unittest` 测试并通过 `scripts/qa_gate.py`。

## Epic 6：MCP 连接稳定性与网络容错
- [ ] **P2-S1**：增强 `app/integrations/mcp_client.py` 的公网连接鲁棒性：
  - 支持 `.env` 可配置超时（默认连接 `20s` / 读取 `60s` / 会话 `90s`）与代理开关（`MCP_TRUST_ENV`，便于解决 Windows TUN/系统代理冲突）；
  - 为瞬时建连/读超时增加 `1` 次轻量自动重试，并输出结构化诊断错误（区分建连/代理超时 vs 服务端查询慢），补充离线单测。

## Epic 7：AI 助手商用级交互控制（暂停 / 撤回 / 重发 / 过程透明）
- [ ] **P2-S2**：扩展 `app/routes/chat.py` 与 `app/agents/chat_graph.py` 的会话与消息管理后端能力：
  - 支持流式生成中断（客户端断开/取消信号及时中止 LLM 流与后续未执行工具调用）；
  - 新增单轮消息撤回 API（删除指定用户消息及对应助手回复）、编辑重发截断 API（从指定轮次截断后续历史）、会话重命名与关键词搜索 API，严格校验用户归属鉴权并补充离线单测。
- [ ] **P2-S3**：升级 `app/static/app.js`、`app/static/index.html` 与 `app/static/workbench.css` 的 AI 助手前端交互：
  - 发送按钮在流式生成中切换为「停止生成」（基于 `AbortController`）并保留已生成内容；
  - 每轮对话提供「撤回」「编辑重发」「重新生成」「一键复制 Markdown」操作；
  - 新增可折叠「工具执行轨迹」卡片（展示调用工具名、是否命中缓存、积分消耗提示）与空会话「电商高频快捷提问卡片」；会话侧边栏补齐搜索与重命名。

## Epic 8：商用级全局界面美化（Design System）
- [ ] **P2-S4**：重构 `app/static/theme.css`、`app/static/styles.css`、`app/static/workbench.css` 与 `app/static/index.html`：
  - 建立统一商用 SaaS Design Tokens（浅灰画布 + 纯白微阴影卡片、细腻 1px 边框、数字等宽 `tabular-nums`、语义色规范、浅色/深色主题切换并持久化至 `localStorage`）；
  - 商业化排版优化：侧边栏视觉层级升级、AI 对话阅读宽度与 Markdown 表格/引用/代码块美化（宽表横向滚动不撑破布局），保持现有所有业务 DOM 钩子兼容并补充静态资源完整性测试。

## Epic 9：财务利润看板与保本 ROI 预警
- [ ] **P2-S5**：在 `app/metrics/calculator.py`、`app/routes/operations.py` 与前端「运营总览」落地财务看板与保本 ROI 预警：
  - 确定性 `Decimal` 核算新增**保本 ROI**（`1 / 毛利率`）及「亏本投放预警」（`ad_roi < breakeven_roi` 时标红预警）；
  - 新增财务总览汇总与按日/按平台趋势接口，更新官方「下载表头模板」纳入 `platform` 与 6 个财务列；
  - 前端「运营总览」顶部新增财务核心 KPI 卡片（缺失字段明确标注而非显示假 `0`）、按平台筛选（天猫/淘宝/京东/拼多多/抖音）及原生 SVG 营收-利润-广告费趋势图，补充离线单测。

## Epic 10：Phase 1 能力管理 UI 与商业交付导出
- [ ] **P2-S6**：升级「设置 → MCP 对接」（`app/static/mcp-settings.js`、`app/routes/settings.py`）：
  - MCP 配置弹窗支持 `stdio` 传输表单（`command` / `args` / 脱敏 `env`）与连通性诊断提示；
  - 新增「缓存与别名管理」接口与面板：展示 `McpQueryCache` 命中统计/缓存条数（支持手动清理）以及 `CategoryAlias` 类目别名列表（支持查看与删除），补充离线单测。
- [ ] **P2-S7**：实现分析报告与对话结论一键导出能力：
  - 支持在 AI 对话、运营日报与财务看板一键导出结构化 Markdown（`.md`）、财务数据 CSV（UTF-8 BOM 兼容 Excel）以及整洁的打印级视图（`window.print()` 专用 `@media print` 样式），补充离线单测。

## Epic 11：Phase 2 全站回归验收与细节打磨
- [ ] **P2-S8**：补齐 Phase 2 前后端契约与安全回归测试（XSS 防护、鉴权隔离、DOM 钩子完整性、响应式布局检查），确保 `scripts/qa_gate.py` 100% 离线通过并输出 Phase 2 交付验收报告。
