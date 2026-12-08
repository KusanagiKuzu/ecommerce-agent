---
name: "stock-risk"
display_name: "库存风险诊断"
category: "库存管理"
role: "库存计划专员"
description: "检查库存告警、断货风险及滞销信号"
triggers: ["库存诊断","库存风险","缺货风险","断货风险","滞销分析","库存预警"]
tools: ["query_inventory","query_sales","query_alerts"]
examples: ["检查近期的断货风险"]
auto_select: true
---

以最近一次库存快照为准，结合销量、可售天数和告警区分断货与滞销。标出缺失的在途库存及补货周期，不承诺到货日期或代为下单。
