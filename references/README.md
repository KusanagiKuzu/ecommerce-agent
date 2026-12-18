# AURA 电商智能体学习资料

2026-12-17 整理。先读[团队报告](../docs/swanyo_sealeap_team_report.md)和[视频时间线](../docs/video_reference_notes.md)，再按任务查阅下方原文。这里收录的是 Bruce Jay 公开维护的三个仓库，未包含 SWANYO 商业系统源码。

## 从哪里开始

| 学习任务 | 本地入口 | 阅读重点 |
| --- | --- | --- |
| 复盘视频 08:38 的广告实验 | [ACOS 诊断](upstream/sealeap-amazon-skills/amazon-skills/amazon-official/sealeap-amazon-acos-diagnostics/SKILL.md) · [AURA 广告诊断](../app/skills/builtin/ad-audit/SKILL.md) | 对比归因周期、利润条件、单变量实验和人工审批 |
| 分析视频 02:16 的竞品提醒 | [Apollo 竞品监控](upstream/sealeap-amazon-skills/amazon-skills/app/apollo/sealeap-apollo-competitor-monitor/SKILL.md) · [AURA 竞品拆解](../app/skills/builtin/competitor-review/SKILL.md) | 区分已有快照和需要授权补查的数据 |
| 调研选品与供应链 | [市场调研](upstream/sealeap-amazon-skills/amazon-skills/app/athena/sealeap-athena-marketplace-research/SKILL.md) · [1688 采购调研](upstream/sealeap-amazon-skills/amazon-skills/app/athena/sealeap-athena-1688-sourcing-research/SKILL.md) | 从市场需求追溯到采购假设 |
| 比较不同平台的广告规则 | [eBay 广告归因](upstream/sealeap-ecommerce-skills/sealeap-amazon-skills/ebay/sealeap-ebay-ad-attribution/SKILL.md) | 对照亚马逊指标，记录平台差异 |
| 筛选界面参考 | [推荐清单](upstream/awesome-design-md-ecommerce/RECOMMENDED.md) · [证据覆盖情况](upstream/awesome-design-md-ecommerce/STATUS.md) | 先核对样本来源，再参考布局与组件 |

## 完整目录

用 Excel 打开 [skills.csv](skills.csv)，按分类、标题或技能目录筛选。相对路径从本目录起算，最后一列指向 GitHub 固定版本。多平台仓库内层目录沿用上游名称，筛选平台时以分类列为准。

| 本地仓库 | 固定版本 | 内容 | 授权 |
| --- | --- | --- | --- |
| [Amazon](upstream/sealeap-amazon-skills/README.md) | [9b84c9dbcb15](https://github.com/xjli360/sealeap-amazon-skills/tree/9b84c9dbcb156b32cc544c6e552b93e580cd32aa) | 604 份技能 | [MIT](upstream/sealeap-amazon-skills/LICENSE) · [NOTICE](upstream/sealeap-amazon-skills/NOTICE) |
| [多平台电商](upstream/sealeap-ecommerce-skills/README.md) | [fd89dce8d1cd](https://github.com/xjli360/sealeap-ecommerce-skills/tree/fd89dce8d1cd55522e19c6ced4fe2c1ce61ada3d) | 198 份技能 | [MIT](upstream/sealeap-ecommerce-skills/LICENSE) · [第三方声明](upstream/sealeap-ecommerce-skills/THIRD_PARTY_NOTICES.md) |
| [设计参考](upstream/awesome-design-md-ecommerce/INDEX.md) | [e4dc419594fa](https://github.com/xjli360/awesome-design-md-ecommerce/tree/e4dc419594fae8b1f5f678e0dc5e335e71b8e3bb) | 2,734 份 DESIGN.md，含历史记录及别名，不能按独立品牌计数 | [MIT](upstream/awesome-design-md-ecommerce/LICENSE) |

## 队友如何获取同一版本

在装有 Git 和 Python 3 的环境中，从 ecommerce-agent 根目录执行下方命令。

```powershell
python references/prepare.py
```

首次运行从 GitHub 下载缺少的仓库，只取指定提交及其完整文件。已有仓库会在本地检查版本、工作区和 Git 对象，再生成目录。发现版本不同或有本地改动时脚本会停止，不会重置文件。

上游文件保存在 Git 忽略的 upstream 目录，团队只需共享本目录的说明、脚本、索引和忽略规则。外部技能未注册到 AURA，未配置第三方服务。后续引入具体文件时请保留授权声明，并单独审查脚本、数据权限和费用。
