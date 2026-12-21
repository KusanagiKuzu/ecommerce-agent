# 聊天调用与持久调查复核

2026-12-21 · dc89973 · 用户截图与隔离复现，未操作原会话

- [聊天循环](../../../app/agents/chat_graph.py)允许模型读取工具结果再选工具。截图中经营诊断、销售、流量、财务、告警共五次，不能据此认定创建了新调查。随后提交、重查各显示零次工具，无对应执行证据。
- [专用入口](../../../app/agents/plan_chat.py)只接收特定格式。离线检查 _COMMAND.match，两句以“那你帮我继续调查”和“确认，直接提交”开头的请求均未命中，“延长广告调查 #1 至7天”命中。未查用户库，第二轮状态未知。
- [后台计划](../../../app/services/business_plans.py)依赖固定，允许编排顺序。授权有效时数据未齐次日重查，执行错误连续三次停止自动重试。[证据代码](../../../app/services/plan_evidence.py)中 10 单或 100 次点击是系统样本提示阈值。模型把它归为自己临时设定有误。8 单是既往数值，未发现把 8 单和 15% 作为预算决策线的授权依据。
- 用内存 SQLite 建 Base 表，调用 [seed](../../../scripts/live_demo.py)，分别对 ChatTools(sessions).query_finance(store="A", days=7) 省略 sku 和传 sku="JKT01"。12 月 8 日整店 3 行汇总销售额、推广费均空，商品 1 行为 200、10、5%。原截图无参数，只复现了可能原因。12 月 8 日起观察 7 天应比较 12 月 1–7 日和 8–14 日，不能用截至 8 日最近七天替代。

首次直接启动测试无进度，终止该进程。按 qa_gate.py 的隔离环境设置 DATABASE_URL 为 sqlite:///:memory:，REDIS_URL 和 RAG_EMBEDDING_MODEL 各为空格，HF_HUB_OFFLINE 为 1。运行 `.venv/Scripts/python.exe -X utf8 -m unittest tests.test_business_plans tests.test_plan_chat tests.test_interventions`，32 项通过，含补数次日复查、进程恢复、延期重批。未覆盖自由聊天假成功、实时模型、真人新手或生产环境。
