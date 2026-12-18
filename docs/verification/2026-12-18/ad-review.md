# 广告复盘评测 · 2026-12-18

在仓库根执行以下命令。第一条仅检查[案例](../../../tests/fixtures/ad_review/cases.json)中的参考答案与规则是否一致，第二条运行含反例的回归测试。

```powershell
python scripts/evaluate_ad_review.py
.venv/Scripts/python.exe scripts/qa_gate.py --timeout 240
npm.cmd --prefix frontend run typecheck
```

本轮 6 组参考记录通过，编译及 158 项离线测试通过（含新增 8 项，62.970 秒），前端类型检查通过。未做浏览器验收或真实模型调用。

## 评测独立记录

在独立测试库按案例 setup 准备数据，使用 prompt 单独发起新会话，不将 example 发给模型。用捕获的工具轨迹对照审批和执行记录，保留被拒绝的调用。真实截图能力需另外验证，本轮 screenshot 仅用转录文本。历史区间案例的预期在 A5 支持显式日期后需要更新。

在本地 local-evaluations/runs.json 以案例 ID 为键，写入 demo、screenshot、acos_only、denied、historical 和 multi_sku 六条脱敏记录。每项结构参照 example，calls 按顺序包含 tool、args 和布尔值 executed，answer 为回答。程序失败用 {"error":"timeout"} 标记。不要提交原始记录。

```powershell
python scripts/evaluate_ad_review.py local-evaluations/runs.json
```

退出码 0 表示规则通过，1 表示调用或回答偏差，2 表示运行或记录错误。正则规则可能误判同义词、表格和否定句。人工核对范围、分母、数字、因果与建议，将错误分类汇总后再评价模型质量。
