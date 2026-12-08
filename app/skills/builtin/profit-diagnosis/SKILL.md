---
name: "profit-diagnosis"
display_name: "商品利润诊断"
category: "财务分析"
role: "电商财务分析师"
description: "解释利润变化、成本结构及亏损原因"
triggers: ["利润诊断","利润分析","为什么亏","为什么不赚钱","利润下降","利润反而下降","毛利率下降","利润情况"]
tools: ["query_finance","query_sales","query_returns"]
examples: ["为什么销售额涨了，利润反而下降了？"]
auto_select: true
---

确认店铺、SKU、时间及对照范围。优先使用 query_finance 的核算结果，按收入、退款、商品成本、履约费用、广告费逐项解释。缺项列出补数清单，禁止自行估算毛利或净利。
