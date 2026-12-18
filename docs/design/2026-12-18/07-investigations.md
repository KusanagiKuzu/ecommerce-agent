# 07 · 经营调查首期设计与操作

2026-12-18 · 首期已采用 · [数据草案](03-data.md) · [验证](../../verification/2026-12-18/investigations.md)

## 任务边界

一个店铺、业务日、SKU 和规则对应一份调查。旧告警允许重算、删除和复用编号，首次创建同时核对这四项、告警编号和当日经营行。旧页面过期时刷新日报，如告警已消失则从调查档案恢复。重复发起不会重开已结束调查。来源编号只描述当时的告警，不用于回查当前证据。

[调查 API](../../../app/routes/investigations.py) 在同一事务写入调查、首次依据和版本 1 的事件。快照保留采集时间、规则说明、风险和白名单内的规则值，不复制用户评价和模型诊断。这里保留的是告警当时提供的指标，旧告警可能没有原始分子、分母或版本，不能据此还原完整报表。每次状态变更追加一条同版本事件。时间点用 UTC，日期沿用经营日。

发起人是初始负责人。已确认的同店成员可接手跟进，操作者记入历史。处理中和待补数可相互转换，也可完成或忽略。结束后只能显式重开至处理中。版本过期返回 409，重新加载核对后再决定。SQLite 写前取得写锁，PostgreSQL 使用行锁，两者均用唯一约束去重。调查状态独立于聊天、告警状态和平台执行，完成调查不产生平台回执。首期没有定时领取或自动执行。

## 逐店开启与回退

1. 在隔离副本核对来源，按店、日、平台对比行数、销售额、推广费、订单和缺失数。旧结构没有外部店铺 ID，同平台同名的来源仍需人工查证，无法确认就不授权。运行应用建表前后各核对一次，授权需要已建新表的副本。
2. 在仓库根执行以下命令，替换为已核对的离线副本和账号。第一行仅审计，第二行授权，第三行用于撤销。输出含经营数据，不入库到 Git。

```powershell
.venv/Scripts/python.exe scripts/investigation_membership.py --db copy.db
.venv/Scripts/python.exe scripts/investigation_membership.py --db copy.db --store 测试通勤店 --grant trial --confirm
.venv/Scripts/python.exe scripts/investigation_membership.py --db copy.db --store 测试通勤店 --revoke trial --confirm
```

3. 管理员也需成员关系。空店名、缺平台、同名多平台和平台漂移会隔离。启动后每次调查请求重新核对成员与历史平台。撤销后刷新页面，越权详情返回 404。设置 `INVESTIGATIONS_ENABLED=false` 并重启可关闭新路由和入口，保留新增表及历史。旧日报、导出、助手仍沿用旧访问逻辑，部署前需单独治理。

## 开发者直接调用

[本地 MCP 服务](../../../scripts/investigation_mcp.py) 用项目虚拟环境的 Python 运行，参数为脚本绝对路径，传输为 stdio。客户端通过进程环境提供 `AURA_PORT` 和本地登录的短期 `AURA_TOKEN`（仅令牌值）。只连接 127.0.0.1，禁用环境代理及重定向。令牌不放在命令行、源码或仓库配置中。过期后重新登录并重启工具。没有注册全局客户端或给线上助手开放新权限。

- 默认只读。用 list_signals(store, day) 查当日信号，list_investigations(store) 查档案，get_investigation(case_id) 取回依据和事件。
- 在允许改动的测试环境设置 `AURA_INVESTIGATION_WRITE=1` 才会注册另外两个工具。open_investigation 使用一条完整信号，update_investigation 使用 case_id、version 和 status。写入权限仍取决于服务器核对的店铺成员。遇到超时先查询现状。
- [冒烟脚本](../../../scripts/smoke_investigations.py) 自建一次性账号、随机回环端口和临时库，实际启动 Uvicorn 和 MCP 子进程，不接收现有站点地址。脚本清空的日报仅属于临时库。
