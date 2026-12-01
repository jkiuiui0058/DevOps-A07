# C 阶段交付：E10/E11 完成，E12 预检及失败定位

成员：陈婉清 / 241250082 / A07。组内角色 C，实验轨道 A。日期：2026-12-01。

这是阶段交付，不宣称 E12 完整成功。现有检测/API/编排代码来自 A，边界回归及 E11/E12 CI 来自 B，均保留原作者归属。

| 内容 | 入口 | 状态 |
| --- | --- | --- |
| 个人报告、版本及恢复记录 | [个人报告.md](个人报告.md) | 已整理 |
| 实现选择与限制 | [ADR.md](ADR.md) | 已整理 |
| AI 参与及本人贡献边界 | [AI_USAGE.md](AI_USAGE.md) | 已整理 |
| 原始证据路径、打包范围与复核 | [证据索引.md](证据索引.md) | 本地离线复核通过，归档不入 Git |
| 可重复执行的离线复核 | [verify_evidence.py](verify_evidence.py)、[verification-summary.json](verification-summary.json) | 352 文件、70 JSON、35 行计时、169 项 E11 哈希、5 次完整追踪重解析 |
| E10 标准矩阵 | [E10-results.csv](E10-results.csv)、[E10-performance-summary.csv](E10-performance-summary.csv)、[E10-gate.json](E10-gate.json) | 30 组通过 |
| E10 自主场景 | [E10-personal-results.csv](E10-personal-results.csv)、[E10-personal-performance-summary.csv](E10-personal-performance-summary.csv)、[E10-personal-gate.json](E10-personal-gate.json) | 二级 include 替换，5 组通过 |
| 新增个人测试 | `lab/labs/e8e10/test_c_241250082.py` | 云端完整17项通过；本地单项复跑通过 |
| 个人测试 CI | `.github/workflows/e10-c.yml` | 已配置；尚无本分支新提交对应的 GitHub Actions 结果 |
| 共享样例与配置 | [dataset.json](dataset.json)、[E12-sample-config.json](E12-sample-config.json) | 已发布、A07 实际全量/增量通过；明确为生成样例 |
| B07 修复预检 | 见个人报告及 verification-summary | FAILED / REPAIR_6001，尚未读取报告或生成补丁 |
| 真实 DRAFT 五阶段及真实项目 | 见个人报告“剩余工作” | 待完成 |

代码基线为 `a9ac84c89ae86e3cde085885c938aaf43d32fb71`，实验时新增个人测试尚未提交。提交后另记贡献 SHA/PR/CI，不能把新提交追溯成原测量的源码身份。

建议本阶段 PR 标题：`test/docs(C): E10 nested-include regression and E11/E12 preflight evidence`。提交范围仅为本目录、个人测试和独立 C 测试工作流。不要提交 `lab/work/`、凭据文档或私有服务备份。本文不执行 commit/push/PR。
