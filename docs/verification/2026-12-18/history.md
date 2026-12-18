# A5 · 历史复盘与审批验证

query_finance 使用 YYYY-MM-DD 的 start_date 和 end_date，包含首尾，最多 365 天。不能同时指定 days。未指定日期时沿用最近 N 天，默认 30 天。compare_ads 要求偶数天。范围校验先于聊天审批，工具执行入口再次校验。

单店单品测试中，11 月 26–29 日的四天数据不含 12 月 4 日的记录。scope.latest_data_date 只反映范围内最新日期，sample_days 统计有记录的不同日期，missing_days 列出空缺日。缺失字段见 missing_fields，缺失日不能补零。空区间保留请求边界。多商品汇总的覆盖天数不能代表每个商品均齐全。

按[审批用例](../../approval_scenarios.md)使用模拟模型和真实本地数据库接口。变更起点或终点均重新审批，拒绝时无新增工具执行。评测中的 historical 已改为十月无数据场景。

## 兼容与回退

财务 API 和助手的汇总、分日、分平台数据增加 spend_share。旧 acos 键继续表示推广费除以总销售额，历史报表不重写。前端类型允许新键缺省，未来展示优先读取新键，保留旧键回退。现有 CSV 不单列 ACOS，保持列顺序。看板和导出仍采用原有相对天数参数，显式区间限助手财务工具。需要撤回时先恢复旧评测，再撤回工具提交，无数据库迁移。

## 实测

- 运行 `.venv/Scripts/python.exe scripts/qa_gate.py --timeout 240`，编译及 163 项离线测试通过，66.845 秒。另一次直接启动的三模块 unittest 长时间未退出，已停止，原因未确认。以隔离环境 QA 结果为准。
- `python scripts/evaluate_ad_review.py` 六组参考答案自检通过，`npm.cmd --prefix frontend run typecheck` 通过。未做真实模型或浏览器交互验收。
