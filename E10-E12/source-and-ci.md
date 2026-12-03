# 基线、PR、SHA 与 CI 记录（B 维护）

## 代码基线

| 项 | 值 |
|---|---|
| 远端 main（本轮汇总基线） | `26af801297f7cf583d78f9d9fea89686c9b3f11a`（PR #20/#21/#22/#23 合并后，2026-12-02 21:38 +0800） |
| B 工作分支 | `e10-e12/b-verification`，已由 PR #20 合并（merge `a9ac84c89ae86e3cde085885c938aaf43d32fb71`） |
| 说明 | 分工 PDF 记录 `2d516fa4…` 已被多次前进；以 main `26af801` 为准 |

## 既有 PR（A）

| PR | 内容 | 状态 |
|---|---|---|
| #14 | E8-E10 个人成果 | 已合并 |
| #15 | E11 集成 | 已合并 |
| #16 | E12 公共实现 | 已合并 |
| #17 | 换行符复核兼容修复 | 按用户意见不合并，不作为前置 |
| #18 | e10-e12/work（分工清单） | 已合并 |
| #20 | B 边界回归测试、E11/E12 CI、镜像源参数化 | 已合并（merge `a9ac84c`） |
| #21 / #22 | C 集成与 E12 联调证据 | 已合并 |
| #23 | A 交接材料 | 已合并 |

## 教学工具链镜像

| 项 | 值 |
|---|---|
| 镜像名 | `course-e8e10:ci` |
| Dockerfile | `lab/labs/e8e10/environment/services/buildchecker/Dockerfile` |
| 基础镜像 | python:3.13-slim（固定 digest，来自 Dockerfile 默认） |
| 工具链 | gcc / make / libc6-dev / strace / git（版本写入镜像内 `/opt/toolchain.lock`） |
| 镜像源 | 可配置：`--build-arg DEBIAN_MIRROR=`、`PIP_INDEX_URL=`（默认清华，保留签名校验） |
| 本地构建 | exit 0（2026-12-01，Docker 29.7.2 / Darwin arm64） |

## CI

| 工作流 | 范围 | 状态 |
|---|---|---|
| `e7-quality-gate.yml` | E7 | 保留，未改动 |
| `e8e10.yml` | E8-E10 | 保留，未改动 |
| `e11e12.yml` | E11/E12（新增） | PR #20 全绿（contract/e11-graph-docker）；main 复跑 https://github.com/jkiuiui0058/DevOps-A07/actions/runs/46893656493 |
| `e10-c-personal.yml` | C 个人回归（C 新增） | main 复跑 https://github.com/jkiuiui0058/DevOps-A07/actions/runs/46893656476 |

main 合并后复跑（2026-12-02，全部 success）：

- E7: https://github.com/jkiuiui0058/DevOps-A07/actions/runs/46893656284
- E8-E10: https://github.com/jkiuiui0058/DevOps-A07/actions/runs/46893656552
- E11-E12: https://github.com/jkiuiui0058/DevOps-A07/actions/runs/46893656493

本地等价运行记录（2026-12-01）：

- 合约测试：`test_api test_api_edges test_orchestrate` → 12 项通过。
- E11：`e11_a.py` → exit 0，4 项契约拒绝按预期。
- E10：`lab.py e10 --track A` → exit 0，30 行一致。

## 待补

- A 原始证据包实际接收后：补包外 SHA256 与 `verify_handoff.py` 复核记录（当前 PENDING_PACKET）。
- 真实 B07/LLM/DRAFT 镜像 digest 引用 C 的 `E12-联调记录.md`，不再重复记录。
- 课程平台提交回执：提交后补录。
- `#17` 保持不合并。
