# P1 自然语言延期与持续任务

功能 677b569，Chrome 联测 e4900ec。按[验收设计](../../design/2026-12-21/assistant-receipts.md)使用模拟经营数据。无真实投放变更、付费模型调用或正式业务库写入。

## 对话和任务

- 已完成复查的调查可用编号指定，省略编号时仅接受相邻助手回复中唯一、重新核权且轮次一致的调查。查看单条经营汇报也可提供该范围。多调查、跨店、引用他人命令、关闭、撤权均不能创建申请。
- 原观察期 1 天，发送「帮我再看七天」可见总计 7 天和新增后 8 天的基期与观察期日期。发送「新增七天」后第 2 轮为 8 天，等待独立审批。重建应用后重发仍只有一份申请。沿用 30 天上限。只识别有限的中文句式。
- 初评与复查快照保存 gaps，每项含来源、日期、指标、补齐方式、是否必要。未到日期不催补，归因窗口未满单独提示。平台预算变更记录可选，缺失时保持未核实。补导日报后由新进程在次日复查，原缺数快照仍可回查。沿用既有授权、过期重批和失败转人工规则。汇报按版本记录已阅，结案独立。

## 复验

1. `.venv/Scripts/python.exe -X utf8 scripts/qa_gate.py --timeout 240` 编译和 287 项通过。前端 typecheck 与 build 通过，构建有大分块提示。
2. `.venv/Scripts/python.exe -X utf8 scripts/qa_replay_browser.py` 和 `.venv/Scripts/python.exe -X utf8 scripts/qa_skills_browser.py` 通过。前者默认临时 SQLite。延期场景由本机 Chrome 通过隔离 HTTP 服务请求真实 FastAPI TestClient 的聊天与历史接口，其他页面数据为测试替身。初始计划由测试夹具准备，审批只作用于模拟首轮。
3. 本机 Docker PostgreSQL 16.16 一次性库，按[回放测试](replay.md)每例独立 schema。运行 PlanChatTest 两项 natural、chat_extension 和 followup_rejects，以及 DurableTests、InterventionTests、BusinessReportTests 全部，共 32 项通过，含进程退出、租约重领、过期、撤权、补数、重复回执。另将同一方式初始化的 PlanChatTest 传入 qa_replay_browser.extension，Chrome 联合 PostgreSQL 四轮通过，核对数据库只有第 2 轮待批且无法领取。临时库已删除。

未做 P2 真人首次使用验收。未验证任意口语改写、真实商家数据或模型自由回答。
