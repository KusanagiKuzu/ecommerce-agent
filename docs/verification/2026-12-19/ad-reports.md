# M2 模拟广告日报验收

2026-12-19 · 6212a3b、b3f7f6e、8931f9a · [契约和入口](../../design/2026-12-19/ad-reports.md)

```powershell
.venv/Scripts/python.exe scripts/qa_gate.py --timeout 240
.venv/Scripts/python.exe scripts/qa_ad_postgres.py --bin "本机 PostgreSQL 的 bin 目录"
npm.cmd --prefix frontend run typecheck
npm.cmd --prefix frontend run build
```

首次全量在原有聊天会话导出测试等待 /chat 响应时超时，原因未定位。原样重跑 194 项通过。补充迁移测试后编译及 195 项通过，82.459 秒。前端类型检查和构建通过，主包仍有体积警告。

本次独立 PostgreSQL 测试使用 npm 包 @embedded-postgres/windows-x64 17.12.0-beta.19 的二进制，未加入项目依赖。脚本自行建立临时集群、随机密码和端口，每个测试使用独立 schema，13 项通过，21.594 秒，正常关闭。与 SQLite 共用接口测试，覆盖旧经营行增量建表、开关回退、权限、跨维度、精度、时间冲突、迟到、批次失效和并发。两线程确认同一预览均成功且仅一条事实，不同批次争用同一版本仅一个成功，另一个 409。

浏览器使用上期模拟 SQLite 副本，关闭调度和外部模型。总览 → 广告报表 → 选择 [CSV](../../../app/importers/ad_demo.csv) → 预览新增两行 → 确认。重新预览显示重复两行且确认禁用。390 像素宽度下表格独立横向滚动，弹窗无横向溢出。通过 HTTP 下载模板，首行来源时间推进一天、归因销售额从 400.00 修订为 450.00，第二条未改。重传原文件判为过期和重复。刷新网页，在 1280 像素宽度查看修订历史，新金额为当前，旧金额标为历史。仅现场检查，未另存截图。未覆盖全部主题与屏宽组合。

未接入实际广告平台、真实账户或付费模型，未执行生产迁移，未验证独立账户权限。归因指标汇总与审批查询留给 B4、B5。
