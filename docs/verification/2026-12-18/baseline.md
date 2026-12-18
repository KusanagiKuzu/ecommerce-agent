# 2026-12-18 · 架构评审基线

来源为[当日评审](../../architecture_review_2026-12-18.md)，包含未提交工作区。以下为评审时的结果，后续文档整理未重复运行应用测试。

| 验证 | 结果 | 限制 |
|---|---|---|
| `.venv/Scripts/python.exe scripts/qa_gate.py --timeout 240` | 编译通过，150 项通过，57.686 秒 | 仅部分全系统测试 |
| `npm.cmd --prefix frontend run typecheck` | 退出码 0 | 未验证实际界面 |
| SQLite 内存库同日重算 | processing 告警原因可改变，空命中后原记录消失 | 需独立存档，不代表生产数据丢失 |

未测真实店铺、真实模型、多进程恢复和生产迁移。
