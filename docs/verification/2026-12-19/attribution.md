# B4 · 从调查单核对广告归因

2026-12-19 · e0c0db8、1a34737、c936298 · [模拟契约](../../design/2026-12-19/ad-reports.md)

## 复现

```powershell
.venv/Scripts/python.exe scripts/qa_gate.py --timeout 240
.venv/Scripts/python.exe scripts/qa_ad_postgres.py --bin "本机 PostgreSQL 的 bin 目录"
.venv/Scripts/python.exe scripts/smoke_investigations.py
npm.cmd --prefix frontend run typecheck
npm.cmd --prefix frontend run build -- --outDir ../local-evaluations/b4-dist
```

编译和全量 200 项通过（74.154 秒）。临时 PostgreSQL 的广告 API 18 项通过（38.174 秒），之后收紧日期格式并在全量 SQLite 测试中追加时间戳拒绝断言。前端类型检查和独立构建通过，主包仍有体积提示。临时 HTTP 与 stdio MCP 验证了商品过滤、两期 ACOS、暂估标记、批次追溯及原调查操作。

## 手算与页面

修订测试的本期使用最新两行，广告花费 10.01，归因销售额 32.01，点击 2，归因订单 1。ACOS 10.01 / 32.01 = 0.312715，点击成本 5.01，订单转化率 50%，客单价 32.01。上期分别为 20%、0.67、33.3333%、10.00。已覆盖跨店、跨层级、错 SKU、撤权、缺日、零分母及站点午夜边界。

在独立演示库导入[商品样例](../../../tests/fixtures/ads/product_review.csv)和[活动样例](../../../app/importers/ad_demo.csv)。调查档案 → JKT01 → 查看归因复盘。最新报表日为 12 月 8 日，默认仍定位告警日 12 月 7 日和前一天。上期与本期花费分别为 80、30 元，归因销售额为 400、300 元，ACOS 为 20%、10%，归因订单为 8、3 单，订单转化率为 8%、5%。本期来源截至 12 月 9 日，七天窗口未满，不能据此判定调整有效。展开来源可见批次、版本和原文件第 3 行。

BAG02 缺商品级报表时停止，不代入活动数据。总览 → 广告报表 → 归因复盘可查看活动，展示广告归因销售额为零和上期缺日的不同原因。390 与 1280 像素宽度弹窗无横向溢出。未另存截图，未覆盖全部主题、视口和用户可用性测试。未接真实平台、真实模型、聊天审批或预算写入。
