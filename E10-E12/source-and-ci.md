# 基线、PR、SHA 与 CI 记录（B 维护）

## 代码基线

| 项 | 值 |
|---|---|
| 远端 main | `2c3cf989d7559b88a172b374216a27f0a64e7307`（PR #18 合并，2026-11-30 19:43 +0800） |
| B 工作分支 | `e10-e12/b-verification`（基于 origin/main） |
| 说明 | 分工 PDF 记录的 `2d516fa4…` 已被 PR #18 前进；B 以核对后的 `2c3cf98` 为准 |

## 既有 PR（A）

| PR | 内容 | 状态 |
|---|---|---|
| #14 | E8-E10 个人成果 | 已合并 |
| #15 | E11 集成 | 已合并 |
| #16 | E12 公共实现 | 已合并 |
| #17 | 换行符复核兼容修复 | 按用户意见不合并，不作为前置 |
| #18 | e10-e12/work | 已合并（本轮 main 来源） |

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
| `e11e12.yml` | E11/E12（新增） | 本地等价验证通过；GitHub run URL PENDING_PUSH |

本地等价运行记录（2026-12-01）：

- 合约测试：`test_api test_api_edges test_orchestrate` → 12 项通过。
- E11：`e11_a.py` → exit 0，4 项契约拒绝按预期。
- E10：`lab.py e10 --track A` → exit 0，30 行一致。

## 待补

- 推送 PR 后补：各工作流实际 run URL、触发 SHA、退出码、artifact 名与回执。
- 真实 B07/LLM/DRAFT 部署与镜像 digest 由 C 提供后并入。
- A 原始包 SHA256 取得后并入。
