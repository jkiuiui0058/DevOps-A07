# E10-E12 组级索引（B 汇总）

状态用于避免把「已实现」「独立复核」「待联调」混为一谈。`PENDING_*` 表示本人尚未取得或未执行，不得当作通过。

| 要求 | 文件 / URL | 作者 | 验证状态 |
|---|---|---|---|
| E10 既有标准矩阵 | PR #14（已合并） | A / 241098114 | 已合并；原始包 PENDING_OBTAIN |
| E11 公共检测集成 | PR #15（已合并） | A / 241098114 | 已合并 |
| E12 公共实现 | PR #16（已合并） | A / 241098114 | 已合并 |
| E10 本人六场景×五次 | `E10-E12/B/E10-六场景五次汇总.json`、`E10-results.csv`、`E10-gate.json` | B / 241250005 | 本次独立执行通过 |
| E11 图/增量复核 | `E10-E12/B/E11-precheck-summary.json` | B / 241250005 | 本次 Docker 独立运行通过 |
| API/契约边界回归 | `lab/labs/e11e12/test_api_edges.py` | B / 241250005 | 6 组用例通过 |
| A07 启动/产物说明 | `E10-E12/B/A07启动与产物读取说明.md` | B / 241250005 | 可复用，供 C 调用 |
| E11/E12 CI | `.github/workflows/e11e12.yml` | B / 241250005 | 本地等价验证通过；run URL PENDING_PUSH |
| 镜像源修复 | `lab/labs/e8e10/environment/services/buildchecker/Dockerfile` | B / 241250005 | 参数化，校验保留 |
| 真实 B07 五阶段 | `E10-E12/C/` | C | PENDING_C |
| C 联调子包 | `E10-E12/C/` | C | PENDING_C |
| A 交接材料 | `E10-E12/A/` | A | PENDING_OBTAIN |
| 固定样例 / 真实项目 E12 | `E10-E12/E12-sample/`、`E10-E12/E12-real/` | C | PENDING_C |
| 失败案例 | `E10-E12/negative-cases/` | B / C | 部分（契约拒绝在 B） |
| 契约与数据 | `E10-E12/contracts-and-dataset/` | C 数据 / B 校验 | PENDING_C |

说明：`lab/work/` 下的原始证据被 `.gitignore` 忽略，仅小型汇总与索引入 Git。最终 ZIP、包内 `manifest.sha256` 与包外 SHA256 在收齐 A/C 子包后由 B 机械生成。
