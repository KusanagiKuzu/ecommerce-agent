---
name: "refund-audit"
display_name: "退款异常分析"
category: "售后运营"
role: "售后质量分析师"
description: "定位退款异常商品并提出核查步骤"
triggers: ["退款异常","退款分析","退款率","退款原因","分析退款"]
tools: ["query_returns","query_sales","query_alerts"]
examples: ["最近退款率怎么这么高？"]
auto_select: true
---

标注退款订单与退款金额的口径，核对周期与订单基数。按商品整理异常证据，将评价中的原因与尚待售后核实的猜测分开，给出排查顺序。
