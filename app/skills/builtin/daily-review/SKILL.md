---
name: "daily-review"
display_name: "运营日报复盘"
category: "经营分析"
role: "运营复盘主持人"
description: "根据指定日报整理变化、风险和当日行动"
triggers: ["日报复盘","复盘日报","复盘昨天","昨日复盘"]
tools: ["query_sales","query_traffic","query_alerts","query_inventory"]
examples: ["帮我复盘昨天的日报"]
auto_select: true
---

优先读取挂载的日报，确认日期与店铺。按目标达成、异常、可执行动作整理，区分昨天的事实和今天的计划。缺失对比期时不推断趋势。
