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
- [x] **P2-S1**：增强 `app/integrations/mcp_client.py` 的公网连接鲁棒性：
  - 支持 `.env` 可配置超时（默认连接 `20s` / 读取 `60s` / 会话 `90s`）与代理开关（`MCP_TRUST_ENV`，便于解决 Windows TUN/系统代理冲突）；
  - 为瞬时建连/读超时增加 `1` 次轻量自动重试，并输出结构化诊断错误（区分建连/代理超时 vs 服务端查询慢），补充离线单测。

## Epic 7：AI 助手商用级交互控制（暂停 / 撤回 / 重发 / 过程透明）
- [x] **P2-S2**：扩展 `app/routes/chat.py` 与 `app/agents/chat_graph.py` 的会话与消息管理后端能力：
  - 支持流式生成中断（客户端断开/取消信号及时中止 LLM 流与后续未执行工具调用）；
  - 新增单轮消息撤回 API（删除指定用户消息及对应助手回复）、编辑重发截断 API（从指定轮次截断后续历史）、会话重命名与关键词搜索 API，严格校验用户归属鉴权并补充离线单测。
- [x] **P2-S3**：升级 `app/static/app.js`、`app/static/index.html` 与 `app/static/workbench.css` 的 AI 助手前端交互：
  - 发送按钮在流式生成中切换为「停止生成」（基于 `AbortController`）并保留已生成内容；
  - 每轮对话提供「撤回」「编辑重发」「重新生成」「一键复制 Markdown」操作；
  - 新增可折叠「工具执行轨迹」卡片（展示调用工具名、是否命中缓存、积分消耗提示）与空会话「电商高频快捷提问卡片」；会话侧边栏补齐搜索与重命名。

## Epic 8：商用级全局界面美化（Design System）
- [x] **P2-S4**：重构 `app/static/theme.css`、`app/static/styles.css`、`app/static/workbench.css` 与 `app/static/index.html`：
  - 建立统一商用 SaaS Design Tokens（浅灰画布 + 纯白微阴影卡片、细腻 1px 边框、数字等宽 `tabular-nums`、语义色规范、浅色/深色主题切换并持久化至 `localStorage`）；
  - 商业化排版优化：侧边栏视觉层级升级、AI 对话阅读宽度与 Markdown 表格/引用/代码块美化（宽表横向滚动不撑破布局），保持现有所有业务 DOM 钩子兼容并补充静态资源完整性测试。

## Epic 9：财务利润看板与保本 ROI 预警
- [x] **P2-S5**：在 `app/metrics/calculator.py`、`app/routes/operations.py` 与前端「运营总览」落地财务看板与保本 ROI 预警：
  - 确定性 `Decimal` 核算新增**保本 ROI**（`1 / 毛利率`）及「亏本投放预警」（`ad_roi < breakeven_roi` 时标红预警）；
  - 新增财务总览汇总与按日/按平台趋势接口，更新官方「下载表头模板」纳入 `platform` 与 6 个财务列；
  - 前端「运营总览」顶部新增财务核心 KPI 卡片（缺失字段明确标注而非显示假 `0`）、按平台筛选（天猫/淘宝/京东/拼多多/抖音）及原生 SVG 营收-利润-广告费趋势图，补充离线单测。

## Epic 10：Phase 1 能力管理 UI 与商业交付导出
- [x] **P2-S6**：升级「设置 → MCP 对接」（`app/static/mcp-settings.js`、`app/routes/settings.py`）：
  - MCP 配置弹窗支持 `stdio` 传输表单（`command` / `args` / 脱敏 `env`）与连通性诊断提示；
  - 新增「缓存与别名管理」接口与面板：展示 `McpQueryCache` 命中统计/缓存条数（支持手动清理）以及 `CategoryAlias` 类目别名列表（支持查看与删除），补充离线单测。
- [x] **P2-S7**：实现分析报告与对话结论一键导出能力：
  - 支持在 AI 对话、运营日报与财务看板一键导出结构化 Markdown（`.md`）、财务数据 CSV（UTF-8 BOM 兼容 Excel）以及整洁的打印级视图（`window.print()` 专用 `@media print` 样式），补充离线单测。

## Epic 11：Phase 2 全站回归验收与细节打磨
- [x] **P2-S8**：补齐 Phase 2 前后端契约与安全回归测试（XSS 防护、鉴权隔离、DOM 钩子完整性、响应式布局检查），确保 `scripts/qa_gate.py` 100% 离线通过并输出 Phase 2 交付验收报告。

---

# Phase 3：商用级前端视觉重设计（分支：`feat/phase3-ui-redesign`，基于 1440×900 真实截图体检）

> 约束：工作分支为 `feat/phase3-ui-redesign`（绝不修改 `main` / `feat/autonomous-dev`）；保持原生 HTML/CSS/JS（`app/static/`，零 Node 构建链）；保留所有既有业务 DOM 钩子与 XSS 防护；每片改动必须通过 `scripts/qa_gate.py` 并在注释/验收中核对 1440×900 & 1280×800 视觉对齐。

## Epic 12：品牌登录页与全局 SaaS 骨架精修（借鉴 Linear / Stripe）
- [x] **P3-S1**：重设计 `app/static/login.html` 与全局侧边栏/顶栏（`app/static/theme.css`、`app/static/styles.css`、`app/static/index.html`）：
  - 登录页升级为左右分栏商用 B2B SaaS 视觉（左侧深邃靛蓝品牌价值展示面板：多平台财务保本 ROI 核算、KlearData 大盘与竞品洞察、多 Agent 协同与知识库 + 玻璃拟态预览卡片；右侧极简纯白登录表单，新增密码显示/隐藏切换与清晰焦点态，移动端自动降级为单栏）；
  - 全局侧边栏与顶栏精修：8px 栅格统一间距、更克制的阴影与 1px 边框层级、优化左下角状态栏（PostgreSQL 状态 + 浅/深色切换 + 用户卡片）对齐与微动效。

## Epic 13：运营总览与财务看板视觉重构（借鉴 Stripe Dashboard / 生意参谋）
- [x] **P3-S2**：修复 `运营总览` 截图体检发现的全部布局与视觉硬伤（`app/static/index.html`、`app/static/app.js`、`app/static/workbench.css`）：
  - 将 6 张财务 KPI 卡片改为 **3×2 均衡网格**（消除 4+2 留白空洞），优化副标题防单字孤立换行（`状态：数据不足（暂不判定）` 完整单行显示）；
  - 修复「营收-利润-广告费趋势」SVG 图例撞色：`销售额` 柔蓝柱、`毛利` 翠绿（`#10B981`）、`净利` 靛紫（`#7C3AED`）、`广告费` 琥珀橙（`#F59E0B`），并为图表底部汇总条增加充足内边距与柔和胶囊样式；
  - 将「平台筛选 / 导出财务 CSV / 打印财务看板」收拢为卡片头部单行工具栏，同时将反幻觉提示语中的开发术语（`已返回 None`）改为面向运营人员的商业化中文表达；
  - 把「经营数据导入」等低频表单优化为更紧凑的折叠/弹窗交互，让首屏聚焦核心 KPI、趋势图与异常诊断。

## Epic 14：AI 运营助手沉浸式工作区重设计（借鉴 Claude / Perplexity）
- [x] **P3-S3**：重设计 `#assistant` AI 助手界面与右侧会话栏（`app/static/index.html`、`app/static/app.js`、`app/static/workbench.css`）：
  - 修复右侧 `会话历史` 严重挤压换行问题：将 `重命名` / `删除` 宽文本按钮改为仅在悬停/当前选中时显示的紧凑 SVG 图标按钮（铅笔 / 垃圾桶），让会话标题、时间戳与消息条数优雅单行对齐；
  - 优化空状态欢迎区：修正副标题单字孤立换行，将 6 张电商快捷提问卡片升级为带场景图标徽章、悬停微抬升与清晰层级的高质感 2×3 卡片网格；
  - 去除沉重的双重外框嵌套，采用大留白居中阅读流（最佳阅读宽）+ 底部悬浮圆角输入坞 + 轻盈可折叠工具轨迹胶囊。

## Epic 15：市场商品动态、选品工作台与 MCP 设置页排版统一
- [x] **P3-S4**：修复 `市场商品动态`（`#product-dynamics`）与 `市场趋势/开发洞察/文案` 视觉细节（`app/static/index.html`、`app/static/app.js`、`app/static/selection-workbench.css`、`app/static/workbench.css`）：
  - 修复 `商品变动分析` 表格全部表头双行折行问题：为表头与分类列加 `white-space: nowrap`、合理列宽、数字列右对齐 `tabular-nums` 及横向滚动容器；
  - 将首屏过重的「添加关注商品」大表单收拢为顶部 `+ 添加关注商品` 按钮展开的抽屉/折叠面板，优先展示关注 KPI 与商品变动明细表；
  - 统一市场趋势、商品开发洞察与文案评分页面的卡片间距、表头与空状态质感。
- [x] **P3-S5**：修复 `设置 → MCP 对接`（`#settings`）与 `业务知识库`（`rag.html` / `rag.css`）排版问题（`app/static/index.html`、`app/static/mcp-settings.js`、`app/static/workbench.css`、`app/static/rag.css`）：
  - 修复 `本地查询缓存与类目别名` 标题与说明并排导致单字换行（`名` 掉到第二行）的问题，改为标题与说明上下堆叠；
  - 统一 MCP 服务器卡片状态徽章、缓存统计卡片（4 列均衡网格）与明细表排版；同步升级 `rag.html` / `rag.css` 视觉 Tokens 与主站保持完全一致。

## Epic 16：Phase 3 视觉一致性回归与全量验收
- [x] **P3-S6**：补齐 Phase 3 前端布局契约测试（验证 3×2 KPI 网格、4 色图例区分、表头防折行、会话悬停图标按钮、商业化提示文案与深浅色主题对比度），全量通过 `scripts/qa_gate.py` 并输出 Phase 3 视觉升级交付清单。

## Epic 17：AI 助手后台异步任务解耦与断线续流（切页/切会话不丢进度）
- [x] **P3-S7**：解耦 `app/routes/chat.py` 与 `app/static/app.js` 的流式对话生命周期：
  - 后端引入基于 `asyncio.Task` 的会话后台任务管理器（按 `conversation_id` 登记，脱离单个 HTTP/SSE 请求生命周期）：发送后先将用户消息落库并启动后台 `asyncio.Task` 持续执行至完成自动落库，客户端断连/切页/刷新**绝不取消后台任务**；
  - 新增活跃任务状态查询与断线重连续流接口（切回生成中会话自动重放已缓冲的 token/工具轨迹并继续实时流式推送；若后台已跑完直接读取完整历史）；
  - 新增显式 `POST /chat/sessions/{conversation_id}/stop` 接口（严格校验会话归属权）：仅在用户主动点击「停止生成」时触发取消，并将已生成的半截内容持久化入库（标注已手动停止），刷新不丢失；
  - 前端切换会话时仅取消当前 UI 订阅而不中断后端生成，并在会话列表展示「生成中」状态指示；补充完整离线单测验证断连继续落库、显式停止保留半截内容及跨用户越权隔离。
