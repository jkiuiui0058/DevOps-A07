# A07 组课程论文个人负责章节草稿（2.1、2.4、4.1–4.3、5.3 及附录）

> **文档说明**：本文档汇总 A07 组在 E2–E14 阶段积累的契约、代码、实验报告与联调证据，完成论文中 **2.1、2.4、4.1、4.2、4.3、5.3 及个人部分附录** 的初稿，供组内审阅.
> **数据口径**：文中所引 `commit`、`job_id`、`trace_id`、SHA-256 及实测数据均取自仓库现有文档、本地留存证据及 10/50/100 多目标 benchmark 实测输出。

---

## 2.1 系统整体架构与数据流

### 2.1.1 四个服务的职责与边界

A07 与 B07 共同构建了一套面向 C/Make 项目的**构建依赖缺陷检测与自动修复系统**。双方共享 E2 阶段确立的公共任务（`schema_version=1.0`）与产物 URI 契约（`artifact://pair07/{job_id}/{file}`），按“环境准备—检测—修复”划分为四个职责解耦的独立服务：

| 服务 | 负责方 | 核心职责 | 对外任务类型 | 关键隔离与安全边界 |
| --- | --- | --- | --- | --- |
| **DRAFT** | B07 | 基于目标仓库与提交生成/验证可构建环境，输出 Dockerfile 与构建日志 | 环境准备（`DRAFT`） | 返回的 `image_ref` 仅在 B07 本地有效，A07 不直接将其作为可用镜像，而是取其 Dockerfile 在本方主机重建并派生分析镜像 |
| **BuildChecker** | A07 | 在干净构建下通过 `strace` 追踪系统调用与 `make -p` 数据库，提取实际/声明依赖图并生成基线缓存 | `FULL_CHECK` | 宿主机仅负责 `git clone`/`checkout` 与镜像检查；构建在 `--network none`、`2 CPU`、`1 GiB`、`256 pids`、非 root、启用 `SYS_PTRACE` 的容器中执行，不挂载 Docker socket |
| **EChecker** | A07 | 读取基线缓存与目标提交源码，对比实际/声明依赖差异，生成 `ERROR_REPORT 1.0` 报告与增量缓存 | `INCREMENTAL_CHECK` | 只消费本服务持有的基线缓存（按 URI 与 SHA-256 校验），不从任意远程地址拉取缓存；支持可选 `input.verify=true` 独立全量对照 |
| **MDFixer** | B07 | 消费增量检测报告，在独立副本中生成修复缺失依赖的 Makefile 补丁并执行内部构建/测试/增量复检 | `REPAIR` | 仅补齐 `MISSING` 依赖，保留 `REDUNDANT` 依赖；消费报告前校验提交号与 SHA-256；通过独立 `read` 只读前缀拉取 A07 报告 |

系统在演进中对应两种部署拓扑：
1. **跨服务器线上联调拓扑（E12–E14 主线）**：A07 后端 `lab/labs/e11e12/api.py` 监听本地 `127.0.0.1:18087`，经独立 HTTPS 网关（`https_gateway.py`）对外提供受信任 TLS 入口；B07 独立托管 DRAFT 与 MDFixer 的 HTTPS 入口。双方通过公网 HTTPS、Bearer Token 及私有只读 capability 前缀交互。
2. **四容器本地 Compose 教学拓扑（E14 前期集成）**：四个服务以同一工具链镜像启动为四个独立容器进程，分别绑定宿主机回环端口 `18081`（`buildchecker`）、`18082`（`echecker`）、`18083`（`draft`）、`18084`（`mdfixer`），配置统一健康检查（`/health`）与资源限额（`1.0 CPU`、`768 MiB`、`128 pids`、`no-new-privileges:true`）。其中仅 `buildchecker` 挂载 `SYS_PTRACE`，仅 `draft` 挂载 Docker socket 以执行候选镜像构建。

### 2.1.2 整体架构与五阶段数据流图

下图展示了四个服务的部署边界，以及在五阶段端到端流程中**源码、缓存、报告和补丁**的传递路径：

```mermaid
flowchart TB
    subgraph Ext["外部代码仓库与编排器"]
        GIT[("Git 仓库<br/>(base commit / target commit)")]
        ORCH["五阶段编排脚本<br/>(统一 trace_id)"]
    end

    subgraph B07["B07 服务域"]
        DRAFT["① DRAFT 服务<br/>环境验证与 Dockerfile 生成"]
        MDFIXER["④ MDFixer 服务<br/>补丁生成与内部复检"]
    end

    subgraph A07["A07 服务域 (HTTPS 网关 + 单 Worker 队列)"]
        BRIDGE["镜像桥接<br/>Dockerfile → 本地 DRAFT 镜像<br/>→ 派生分析镜像"]
        BC["② BuildChecker 服务<br/>FULL_CHECK (strace + make -p)"]
        EC["③ EChecker 服务<br/>INCREMENTAL_CHECK (GCC -MM / 缓存复用)"]
        RECHECK["⑤ A07 独立复验<br/>Docker Worker 应用补丁 + 全量复检 + 增量重建"]
        STORE[("产物与状态存储<br/>artifact://pair07/{job_id}/<br/>report.json | cache.json | evidence.tar.gz")]
    end

    ORCH -->|"① 提交 base/target 仓库信息"| DRAFT
    GIT -.->|"源码拉取"| DRAFT
    DRAFT -->|"返回 Dockerfile"| BRIDGE
    BRIDGE -->|"派生分析镜像"| BC
    BRIDGE -->|"派生分析镜像"| EC

    ORCH -->|"② POST /v1/full-check-jobs (base)"| BC
    GIT -.->|"源码 (base)"| BC
    BC -->|"写入 cache.json / report.json"| STORE

    ORCH -->|"③ POST /v1/incremental-check-jobs (target + baseline URI/SHA)"| EC
    GIT -.->|"源码 (target)"| EC
    STORE -->|"基线缓存 cache.json"| EC
    EC -->|"写入新 cache.json / ERROR_REPORT report.json"| STORE

    ORCH -->|"④ POST REPAIR (md_report_uri + md_report_sha256)"| MDFIXER
    GIT -.->|"源码 (target)"| MDFIXER
    STORE -->|"GET /read/<token>/pair07/{job_id}/report.json"| MDFIXER
    MDFIXER -->|"返回 git_patch (accepted=true)"| ORCH

    ORCH -->|"⑤ target 源码 + git_patch"| RECHECK
    GIT -.->|"源码 (target)"| RECHECK
    RECHECK -->|"独立复验报告 (MISSING=0, 25→27)"| ORCH
```

### 2.1.3 五阶段数据交接明细

| 阶段 | 执行方 | 核心输入 | 核心输出 | 传递介质与校验锚点 |
| --- | --- | --- | --- | --- |
| **① 环境准备** | B07 DRAFT → A07 桥接 | 仓库 URL、`commit`、构建/验证命令 | `Dockerfile` → A07 派生分析镜像 | JSON 返回 Dockerfile 文本；A07 校验并记录 `dockerfile_sha256` 与派生镜像 ID |
| **② 全量基线检测** | A07 BuildChecker | `base` 提交源码、派生分析镜像、`configuration_id` | `cache.json`、`report.json`、`evidence.tar.gz` | 持久化于 A07 任务目录，生成 `artifact://pair07/{full_job_id}/*` 及 SHA-256 |
| **③ 增量检测** | A07 EChecker | `target` 提交源码、② 的 `cache.json` URI 与 SHA-256 | 本轮 `report.json`（`ERROR_REPORT 1.0`）、新 `cache.json`、`evidence.tar.gz` | 入队前校验 `base_commit`、`configuration_id`、`repository.url` 与 `cache.json` SHA-256 |
| **④ 补丁修复** | B07 MDFixer | `target` 提交源码、③ 的 `report.json` URI 与 SHA-256、复检参数 | `git_patch`、`accepted`、内部 `recheck` 结果 | B07 经只读前缀拉取 `report.json`，核对字节 SHA-256 与提交号 |
| **⑤ 独立复验** | A07 独立 Docker Worker | `target` 提交源码、④ 返回的 `git_patch`、派生分析镜像 | 全量复检报告、增量重建日志与输出断言 | 独立检出副本应用补丁，验证 `MISSING=0`、保留 `REDUNDANT`、修改头文件后不 clean 重建 |

> **说明**：各阶段通过统一的 `trace_id` 串联，所有产物传递均以**逻辑 URI + 完整 SHA-256** 绑定，避免因隐式路径、旧报告复用或传输字节篡改导致下游基于错误输入做出决策。

---

## 2.4 API 服务设计与跨组接口

A07 检测 API（`lab/labs/e11e12/api.py`）基于 Python 标准库 `ThreadingHTTPServer` 实现，对外暴露 `schema_version=1.0` 的异步任务接口，后台使用单线程执行器（`ThreadPoolExecutor(max_workers=1)`）串行调度 Docker worker，避免多任务并发争抢宿主机资源或互相污染构建目录。

### 2.4.1 接口清单与状态机

| 端点 | 方法 | 鉴权方式 | 作用 |
| --- | --- | --- | --- |
| `/health` | `GET` | 无需鉴权 | 健康探针，返回 `{"status": "ok", "service": "a07-detection", "schema_version": "1.0"}` |
| `/v1/full-check-jobs` | `POST` | `Bearer <API_TOKEN>` | 提交全量检测任务（`job_type=FULL_CHECK`） |
| `/v1/incremental-check-jobs` | `POST` | `Bearer <API_TOKEN>` | 提交增量检测任务（`job_type=INCREMENTAL_CHECK`） |
| `/v1/jobs` | `POST` | `Bearer <API_TOKEN>` | 统一任务提交入口（支持上述两种 `job_type`） |
| `/v1/jobs/{job_id}` | `GET` | `Bearer <API_TOKEN>` | 查询任务状态、执行时间戳、输出摘要与产物元数据 |
| `/v1/artifacts/pair07/{job_id}/{file}` | `GET` | `Bearer <API_TOKEN>` | 下载指定任务的白名单产物，响应头附带 `X-Artifact-Sha256` |
| `/read/<ARTIFACT_TOKEN>/pair07/{job_id}/{file}` | `GET` | URL 私有 capability 前缀 | 只读产物下载入口，用于兼容 B07 当前不发送 `Authorization` 头的 `_fetch_report` 下载器 |

任务状态遵循确定性状态机：`QUEUED → RUNNING → {SUCCEEDED | FAILED | TIMED_OUT | CANCELLED}`（当前未开放取消接口）。所有任务请求与状态均持久化到 `<data>/{job_id}/request.json` 与 `state.json`；服务端重启时，已完成任务保持原状，未完成任务（`QUEUED`/`RUNNING`）自动标记为 `FAILED`，错误码 `ANALYSIS_5001`（`SERVER_RESTARTED`），调用方可使用新的幂等键重试。

### 2.4.2 一次检测任务的完整交互流程

下面以 E13 阶段真实记录的一次增量检测任务为例（`trace_id=trace-e13-a07-6415b24606504c01a6e816778ea84af2`，前置全量任务 `job-6b15a67c5ab749ac9762278d173a0b66`，本次增量任务 `job-5bf4cf1c2e854b97bfbbe9e57026fd2e`），说明异步提交、状态查询、幂等处理、产物下载与校验的全过程：

```mermaid
sequenceDiagram
    autonumber
    participant C as 调用方 / 编排器
    participant API as A07 API 服务
    participant W as 单线程 Worker + Docker
    participant B as B07 MDFixer

    C->>API: POST /v1/incremental-check-jobs (Bearer + idempotency_key + baseline URI/SHA)
    Note over API: 校验 schema/allowlist/SHA/commit<br/>计算完整请求 request_hash<br/>读取并校验 baseline cache.json
    API-->>C: HTTP 202 Accepted (job_id=job-5bf4..., status=QUEUED)

    opt 重复提交 / 幂等冲突
        C->>API: 同 idempotency_key + 同请求体
        API-->>C: HTTP 202 (返回同一 job_id)
        C->>API: 同 idempotency_key + 修改请求体(含 trace_id)
        API-->>C: HTTP 409 IDEMPOTENCY_CONFLICT
    end

    API->>W: 入队执行 (git clone --no-checkout + detach checkout)
    Note over W: 无网络容器执行 worker.py<br/>超时则 kill 进程组并 docker rm -f
    W-->>API: 写入 report.json / cache.json / evidence.tar.gz

    C->>API: GET /v1/jobs/job-5bf4...
    API-->>C: HTTP 200 (status=RUNNING, 08:31:05Z)
    C->>API: GET /v1/jobs/job-5bf4...
    API-->>C: HTTP 200 (status=SUCCEEDED, 08:31:07Z, artifacts + sha256)

    C->>API: GET /v1/artifacts/pair07/job-5bf4.../report.json (Bearer)
    API-->>C: HTTP 200 + X-Artifact-Sha256: 7a0e0889...

    C->>B: POST REPAIR (md_report_uri + md_report_sha256)
    B->>API: GET /read/<artifact_token>/pair07/job-5bf4.../report.json
    API-->>B: HTTP 200 + X-Artifact-Sha256: 7a0e0889...
```

#### （1）异步提交与参数校验
客户端向 `POST /v1/incremental-check-jobs` 发送 JSON 请求（请求体大小限制 `1..65536` 字节，超限返回 400）。`input` 必须包含完整 40 位 SHA 的 `commit` 与 `base_commit`，且 `repository.url` 必须位于运维 allowlist 中、不得内嵌用户名/密码；`environment.project_root` 固定为 `/workspace/project`，镜像必须位于本机 allowlist 或指定前缀下（服务绝不拉取请求者任意镜像）；`build.timeout_seconds` 范围为 `1..900`。

> **注（可选全量对照字段）**：PR #28（`aa4a4de`）起，`INCREMENTAL_CHECK` 支持可选布尔字段 `input.verify`（默认 `false`，跳过 `strace` 全量对照以提升增量响应速度；设为 `true` 时执行独立全量检查并对比 `actual`/`declared`/`findings`）。该字段与 `input.build.verify_command`（程序运行验证命令）相互独立。

校验通过后，服务端立即生成 `job_id = "job-" + uuid4().hex`，落盘 `request.json`、`baseline.json` 与 `state.json`，并返回 **HTTP 202**：
- `job_id`: `job-5bf4cf1c2e854b97bfbbe9e57026fd2e`
- `status`: `QUEUED`
- `execution.created_at`: `2026-12-05T08:31:03.469862+00:00`

#### （2）状态查询与终态结果
客户端轮询 `GET /v1/jobs/job-5bf4cf1c2e854b97bfbbe9e57026fd2e`：
- `2026-12-05T08:31:05.730431+00:00` → HTTP 200，`status=RUNNING`
- `2026-12-05T08:31:07.838394+00:00` → HTTP 200，`status=SUCCEEDED`（实际运行 `08:31:03.470Z` 至 `08:31:06.204Z`，约 2.7 秒）

终态 `output` 返回 `reused`、`refreshed`、`added`（`[["MISSING", "main.o", "policy.h"]]`）、`resolved`、`comparison`（`actual_equal`/`declared_equal`/`findings_equal` 均为 `true`）以及三类产物的逻辑 URI、SHA-256 与字节数（`report.json` 702 B、`cache.json` 1734 B、`evidence.tar.gz` 19083 B）。响应序列化时自动剔除内部字段 `request_hash`。

#### （3）幂等处理
`input.idempotency_key`（1–128 字符）在服务实例维度唯一。服务端在 `submit()` 中对**整个规范化请求**（`json.dumps(request, sort_keys=True)`，**包含 `trace_id`**）计算 SHA-256 作为 `request_hash`：
- 若 `idempotency_key` 已存在且 `request_hash` 相同：直接返回原任务的公开状态（HTTP 202，同一 `job_id`），不重复入队。
- 若 `idempotency_key` 已存在但 `request_hash` 不同（哪怕仅修改 `trace_id`）：拒绝并返回 **HTTP 409 `IDEMPOTENCY_CONFLICT`**，防止不同追踪链的请求静默复用旧结果。
- 幂等索引在进程重启时从 `job-*/state.json` 重建。

#### （4）产物下载与跨组只读适配
普通调用方携带 `Authorization: Bearer <API_TOKEN>` 访问 `GET /v1/artifacts/pair07/{job_id}/{file}`。服务端对 `file` 实施严格白名单，仅允许 `report.json`、`cache.json`、`evidence.tar.gz`，且通过 `artifact://pair07/` 前缀与 `job-[a-f0-9]{32}` 正则阻止路径穿越或读取 `state.json`、Git 目录等内部文件。响应头固定携带 `X-Artifact-Sha256`（例如本次 `report.json` 返回 `7a0e0889b8e4fd4f72e1157c0984efbc349f92a519d08fe8727a395cd7485ca5`，与响应体字节及终态元数据一致）。

针对 B07 现有 `_fetch_report` 不支持附加 `Authorization` 头的现实约束，A07 在不修改 URI 契约的前提下提供只读 capability 前缀 `GET /read/<ARTIFACT_TOKEN>/pair07/{job_id}/{file}`（要求两个 token 长度均不少于 24 字符）。B07 只需将 `MDFIXER_ARTIFACT_BASE_URL` 配置为 `<A07地址>/read/<ARTIFACT_TOKEN>`，即可仅读取三类白名单产物，无法访问任何控制或状态查询接口；同时 HTTP 服务端覆写了 `log_message` 以避免将凭据、私有前缀或请求体写入日志。

#### （5）版本与哈希校验及错误码汇总
`INCREMENTAL_CHECK` 在**入队之前**即读取 `baseline.actual_graph_uri` 指向的本地 `cache.json` 字节并执行四重校验，任意失败均直接拒收，避免浪费容器执行资源：

| 校验层 | 异常场景 | HTTP 状态码 | 错误标识 / 说明 |
| --- | --- | --- | --- |
| 鉴权层 | 缺少或错误的 Bearer Token | `401` | `UNAUTHORIZED` |
| 幂等层 | 同 `idempotency_key` 不同请求体 | `409` | `IDEMPOTENCY_CONFLICT` |
| 基线存在性 | 引用不存在或未完成的任务产物 | `400` | `ARTIFACT_NOT_READY` / `ARTIFACT_NOT_FOUND` |
| 完整性校验 | `cache.json` 实际字节 SHA-256 与请求不符 | `400` | `ARTIFACT_HASH_MISMATCH` |
| 版本一致性 | `cache.json` 的 `commit` / `configuration_id` / `repository_url` 不匹配 | `400` | `STALE_REPORT` |
| 契约/输入层 | 缺失字段、非白名单仓库/镜像、非 40 位 SHA、非法 `verify` 类型 | `400` | 对应校验错误信息 |
| 执行层（A07） | 构建或克隆超时 / 其他运行失败 / 服务重启中断 | 任务终态 `TIMED_OUT` / `FAILED` | `EXEC_4002` / `ANALYSIS_5001`（`SERVER_RESTARTED`） |
| 消费层（B07 MDFixer） | 报告提交与 HEAD 不符 / 报告字节 SHA-256 不符 | 任务终态 `FAILED` | `REPAIR_6002`（`STALE_REPORT`）/ `REPAIR_6004` |

---

## 4.1 核心功能验证

### 4.1.1 运行环境

BuildChecker 教学参考实现（`A-buildchecker/services/buildchecker/buildchecker/fullcheck.py`，版本 `0.2.0-teaching`）封装于 `A-buildchecker/services/buildchecker/Dockerfile` 中：

| 配置项 | 实际值 |
| --- | --- |
| 基础镜像 | `python:3.13-slim@sha256:f82c96458eedc847b233e582eb31336f4954b39cae020b6dcf5b3ed0e5cbcd74` |
| 系统工具链 | `gcc`、`make`、`libc6-dev`、`strace`、`git`（构建时写入 `/opt/toolchain.lock`） |
| Python 依赖 | 通过 `requirements-dev.lock` 启用 `--require-hashes` 安装 |
| 运行用户与环境 | 普通用户 `app`（UID `10001`），`LC_ALL=C.UTF-8`，`TZ=UTC` |
| 容器隔离参数 | `--network none`、`cpus=2`、`mem_limit=1g`、`pids_limit=256`、`cap_add: [SYS_PTRACE]`、`no-new-privileges:true` |
| E6 集成验证镜像 | 标签 `course1027-buildchecker:241250082`，镜像 ID `sha256:92f77bd045fe08ed5a77b4092d5cf08edc1901cc059142ae0f8f52a778e36ad6`（源码提交 `a8d0fb37c2e8c79f6fc1037c15ba5101383ffcce`） |
| 追踪命令 | `strace -ff -s 4096 -o /evidence/trace/t -e trace=%file,%process make -p app` |

> **注**：E6 集成构建时因 Docker Hub 直连超时且镜像代理获取 `docker/dockerfile:1` 返回 500，实际使用临时 Dockerfile 副本（仅移除首行 `# syntax=docker/dockerfile:1`）完成构建；服务内 18 项 `pytest` 全部通过（退出码 0）。

### 4.1.2 缺失与冗余依赖检测（E6 固定样例 `md-rd`）

#### 样例输入与预期结果
采用 `A-buildchecker/fixtures/md-rd/` 样例：
- `config.h`：`#define VALUE 1`
- `unused.h`：未被任何源文件包含的空/占位头文件
- `main.c`：包含 `<stdio.h>` 与 `"config.h"`，打印 `VALUE`
- `Makefile` 第 6 行错误声明为 `main.o: main.c unused.h`（遗漏 `config.h`，多余 `unused.h`）

**预期结果**：BuildChecker 应报告 `MISSING(main.o, config.h)` 与 `REDUNDANT(main.o, unused.h)` 两条缺陷；通过 `--fixed` 在独立副本将第 6 行修正为 `main.o: main.c config.h` 后，缺陷应清零，且除 `Makefile` 外其余输入文件 SHA-256 不变。

#### 实际输出对比

| 指标 | 修复前（`before`） | 修复后（`after`） |
| --- | --- | --- |
| `trace_id` | `e6-17ca9477500f4c96bb4c48d0d7347fd7` | `e6-49f9153f1d9348b2ac14164457b5cef3` |
| 报告状态 / `elapsed_ms` | `SUCCEEDED` / `182 ms` | `SUCCEEDED` / `181 ms` |
| `clean` / `build` 退出码 | `0` / `0` | `0` / `0` |
| runner CLI 退出码 | `1`（发现缺陷） | `0`（无缺陷） |
| `Makefile` SHA-256 | `fd1dcd76...c64772f` | `128069c9...e1f400ae` |
| `config.h` / `main.c` / `unused.h` SHA-256 | 分别固定 | 与修复前完全一致 |
| `findings` 数量与内容 | **2 条**：`MISSING(main.o, config.h)`、`REDUNDANT(main.o, unused.h)` | **0 条**（`[]`） |

修复前 `findings.json` 实际摘录（含系统调用与 Make 数据库证据锚点）：

```json
{
  "findings": [
    {
      "type": "MISSING",
      "target": "main.o",
      "dependency": "config.h",
      "evidence": [
        { "source": "system_call", "trace_file": "t.15", "line": 579, "pid": 15, "operation": "openat" },
        { "source": "system_call", "trace_file": "t.16", "line": 23, "pid": 16, "operation": "openat" }
      ],
      "declared_dependencies": ["main.c", "unused.h"]
    },
    {
      "type": "REDUNDANT",
      "target": "main.o",
      "dependency": "unused.h",
      "evidence": [
        { "source": "make_database", "artifact": "make-db.txt", "line": 1053, "declaration": "main.o: main.c unused.h" }
      ]
    }
  ]
}
```

运行 `verify_e6_evidence.py` 复核输出 `passed=true`、`2 → 0`、`changed_inputs=["Makefile"]`（退出码 0）。

### 4.1.3 缺失依赖修复前后的增量构建变化（传感器校准项目）

为验证自动修复补丁在真实缺失依赖场景下的实际构建语义，采用 A07 维护的传感器校准项目（分支 `sample/e13-a07-calibration`，对应仓库 `demo/base/` 与 `demo/target/`）：
- `base` 提交 `cdc3c99870aeee0578cbd98302a5acca67869ba6` → `target` 提交 `eaf7106a66068044d9b42d7fc199f5c24673e632`。
- `sensor.h` 定义 `RAW_READING=20`、`SENSOR_OFFSET=2`；`target` 版本新增 `policy.h` 定义 `POLICY_CORRECTION=3`，并在 `main.c` 中输出 `sensor_reading() + POLICY_CORRECTION`（初始输出 `25`）。
- `Makefile` 第 8 行仍为 `main.o: main.c sensor.h`，遗漏 `policy.h`。

**检测输出与修复补丁**：EChecker 准确报出唯一缺陷 `MISSING(main.o, policy.h)`（定位 `Makefile` 第 8 行）。MDFixer 生成的补丁（SHA-256：`c80b1b858fa113c6d6e208ea494f507b9f964f5c6567c684519d295d0b9c2188`）如下：

```diff
diff --git a/Makefile b/Makefile
--- a/Makefile
+++ b/Makefile
@@ -5,7 +5,7 @@
 app: main.o helper.o
 	$(CC) $(CFLAGS) main.o helper.o -o app
 
-main.o: main.c sensor.h
+main.o: main.c sensor.h policy.h
 	$(CC) $(CFLAGS) -c main.c -o main.o
 
 helper.o: helper.c sensor.h
```

**修复前后对比（将 `policy.h` 中 `POLICY_CORRECTION` 从 `3` 改为 `5` 后执行不 clean 的 `make app`）**：
- **修复前**：Make 认为 `app` 已是最新，未重新编译 `main.o`，程序仍输出 **`25`**（漏编译）；仅在执行 `make clean && make app` 后才输出 `27`。
- **修复后**：A07 独立复验（`E13-E14/E14/evidence/live-20261218-final/program-check.log`）实际输出如下，`MISSING` 降为 `0`，且仅重新编译 `main.o`（未重编 `helper.o`），输出由 **`25` 变为 `27`**：

```text
rm -f app main.o helper.o
gcc -O0 -c main.c -o main.o
gcc -O0 -c helper.c -o helper.o
gcc -O0 main.o helper.o -o app
test "$(./app)" = "$(cat expected.txt)"
BEFORE=25
gcc -O0 -c main.c -o main.o
gcc -O0 main.o helper.o -o app
AFTER=27
```

此外，在 E12 共享样例（`pair07-e12-sample`，同时含缺失依赖 `config.h`/`extra.h` 与冗余依赖 `unused.h`）的联调中，MDFixer 补丁（SHA-256 `e5532ee1...`）仅追加缺失头文件，修复后 `MISSING=0` 且 `REDUNDANT(main.o, unused.h)` 被完整保留，符合“不自动删除冗余声明”的设计约束。

---

## 4.2 增量检测正确性与性能实验

本节分三个层次评估 EChecker 的增量检测能力：（1）E10 阶段两目标教学基线的六类变化正确性与扫描耗时；（2）E11 真实 Git 跨提交集成与 PR #28 目标级选择性缓存演进；（3）不同规模（10/50/100 目标）下的扫描耗时、重算数量与缓存复用率。

### 4.2.1 E10 六场景正确性与性能对照（两目标，全局保守失效）

在 E10 阶段，EChecker 采用双源文件（`main.o`、`helper.o`）显式规则与全局保守失效策略，仅统计依赖扫描耗时（不含完整 clean 构建）。B 角色（241250005）与 C 角色（241250082）分别在各自环境中对标准六类变化各独立运行 5 次（共 30 组），C 角色另增二级头文件 `#include` 替换场景 5 次（共 35 组）。

**正确性结果**：全部 **30/30（B）** 与 **35/35（C）** 次运行中，增量检测输出的 `actual`、`declared` 与 `findings` 三项均与独立全量检测完全一致（`equal=True`），无一例漏报或误报。

**扫描耗时与复用统计（单位：ms，中位数）**：

| 变更场景 | `reused` / `refreshed` | 缓存复用率 | B 增量中位数 (ms) | B 全量中位数 (ms) | B 加速比 (`full/inc`) | C 增量中位数 (ms) | C 全量中位数 (ms) | C 加速比 (`full/inc`) |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `unchanged`（无变化） | 2 / 0 | 100.0% | 2.39 | 8.06 | 3.37× | 2.86 | 16.28 | 5.70× |
| `body`（仅改函数体） | 2 / 0 | 100.0% | 1.98 | 7.99 | 4.04× | 3.38 | 22.29 | 6.60× |
| `declaration`（仅改 Makefile 声明） | 2 / 0 | 100.0% | 2.03 | 7.82 | 3.86× | 3.19 | 16.69 | 5.23× |
| `include`（修改 `#include`） | 0 / 2 | 0.0% | 7.83 | 7.80 | 1.00× | 16.68 | 16.42 | 0.98× |
| `flags`（修改编译选项） | 0 / 2 | 0.0% | 8.68 | 9.38 | 1.08× | 15.98 | 15.31 | 0.96× |
| `header`（修改头文件） | 0 / 2 | 0.0% | 9.54 | 8.60 | 0.90× | 17.42 | 17.19 | 0.99× |
| `nested-include-replacement`（C 扩展） | 0 / 2 | 0.0% | — | — | — | 18.14 | 16.84 | 0.93× |

```mermaid
xychart-beta
    title "E10 六场景中位数扫描耗时对比（C 组，n=5，单位：ms）"
    x-axis ["unchanged", "body", "declaration", "include", "flags", "header"]
    y-axis "扫描耗时 (ms)" 0 --> 25
    bar "增量扫描 (inc)" [2.86, 3.38, 3.19, 16.68, 15.98, 17.42]
    bar "全量扫描 (full)" [16.28, 22.29, 16.69, 16.42, 15.31, 17.19]
```

**结果分析**：
- 当变更未触及预处理指令或编译选项（`unchanged`、`body`、`declaration`）时，两目标全部命中缓存（复用率 **100%**），跳过 `gcc -MM` 调用，中位数加速比达 **3.37–4.04×（B）** 和 **5.23–6.60×（C）**。
- 当变更触发全局失效（`include`、`flags`、`header`）时，因双目标基线极小且增量路径需额外执行缓存键读取与比较，增量耗时与全量接近甚至略慢（`0.90–0.99×`），如实反映小规模下全局保守失效的边界开销。

### 4.2.2 跨提交真实 strace 集成与目标级选择性缓存演进

1. **E11 真实 Git 跨提交集成**：将 BuildChecker `strace` 实际依赖图投影并转换为 EChecker 基线缓存（基线 `5c81c367...`），分别对比 `helper()` 函数体修改（`82f41c28...`，`reused=[main.o, helper.o]`）与新增 `extra.h` include（`56899fdd...`，`refreshed=[main.o, helper.o]`）。两场景增量与目标版本全量 `strace` 对照的三项结果均一致；四类异常报告检查（外层/内层 `commit` 错配 → `STALE_REPORT`、`schema_version` 错配 → `SCHEMA_MISMATCH`、内容篡改 → `ARTIFACT_HASH_MISMATCH`）均在进入 `scan()` 前拒绝；离线校验 `169` 个证据文件并重解析 `4` 次完整 `strace` 全部一致。
2. **PR #28 目标级选择性复用（`aa4a4de`）**：为消除“修改单个 `.c` 的 `#include` 导致全部目标重算”的保守性，`lab/labs/e8e10/lab.py` 将缓存升级为 `cache_version=2`。仅当项目头文件集合（`headers`）或编译器身份发生变化时才整体失效；否则针对每个目标独立检查其编译命令与实际依赖文件的预处理指令列表（经物理续行拼接与注释剥离），仅重算受影响目标。`lab/labs/e8e10/test_targets.py` 通过 8 项契约测试覆盖动态目标发现、单目标 include 增删、共享头文件、条件编译指令（`#if 0 → #if 1`）、仅改声明、目标增删与编译选项变化。

### 4.2.3 不同规模下的性能基准实验（10 / 50 / 100 目标）

采用仓库内 `lab/labs/e8e10/test_targets.py --benchmark` 评估目标级选择性缓存在多目标规模下的扩展性：
- **实验设计**：分别构造 `10`、`50`、`100` 个 `.o` 目标（`unit_000`..`unit_N`），先对初始版本做冷扫描生成 `old`；随后仅在最后一个源文件 `unit_{N-1}.c` 顶部添加 `#include "extra.h"`（`extra.h` 已存在，故不触发 `headers` 集合变化）。对每个规模执行 **3 轮独立交替** 的冷/热扫描（每轮热扫描均基于编辑前的 `old`），取中位数并严格断言热/冷扫描的 `actual`、`declared`、`findings` 完全一致。
- **实测环境**：Linux 云主机，提交 `aa4a4de`，Python 3.12.3，GCC 13.3.0（Ubuntu 构建）。`lscpu` 报告处理器名称为 `General Purpose Processor`，BIOS 型号为 `pc-i440fx-4.1 CPU @ 2.0GHz`。[终端原始输出](evidence/4.2-benchmark.txt)
- **复现命令**（需在配备 `python3.11+`、`gcc`、`make`、`git` 的 Linux/Docker 环境中执行）：

```bash
python3 lab/labs/e8e10/test_targets.py --benchmark
```

| 目标规模（个） | 复用数量 (`reused`) | 重算数量 (`refreshed`) | 缓存复用率 | 热扫描中位数 `hot_median_s` (s) | 冷扫描中位数 `cold_median_s` (s) | 加速比 (`cold/hot`) | 全量/增量一致性 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| 10 | 9 | 1 | 90.0% | 0.014656 | 0.074289 | 5.07× | 断言一致 |
| 50 | 49 | 1 | 98.0% | 0.021817 | 0.306356 | 14.04× | 断言一致 |
| 100 | 99 | 1 | 99.0% | 0.029495 | 0.568587 | 19.28× | 断言一致 |

```mermaid
xychart-beta
    title "不同目标规模下冷/热扫描中位数耗时对比（单位：ms）"
    x-axis ["10 目标", "50 目标", "100 目标"]
    y-axis "扫描耗时 (ms)" 0 --> 650
    bar "增量热扫描 (hot)" [14.66, 21.82, 29.50]
    bar "全量冷扫描 (cold)" [74.29, 306.36, 568.59]
```

```mermaid
xychart-beta
    title "不同目标规模下复用与重算目标数量"
    x-axis ["10 目标", "50 目标", "100 目标"]
    y-axis "目标数量 (个)" 0 --> 100
    bar "复用数量 (reused)" [9, 49, 99]
    bar "重算数量 (refreshed)" [1, 1, 1]
```

```mermaid
xychart-beta
    title "不同目标规模下的缓存复用率"
    x-axis ["10 目标", "50 目标", "100 目标"]
    y-axis "缓存复用率 (%)" 0 --> 100
    line [90.0, 98.0, 99.0]
```

**结果分析**：
- 在单目标新增 `#include`（目标头文件已存在）的场景下，目标级选择性缓存将重算数量稳定控制在 **1 个目标**，缓存复用率随规模从 **90.0%**（10 目标）提升至 **98.0%**（50 目标）和 **99.0%**（100 目标），且每轮热扫描的 `actual`、`declared`、`findings` 均与冷扫描完全一致。
- 目标规模从 10 增至 100 时，冷扫描中位数由 `0.074289 s` 增至 `0.568587 s`（约 **7.65×**），热扫描中位数由 `0.014656 s` 增至 `0.029495 s`（约 **2.01×**）。按冷扫描与热扫描中位数之比计算，加速比由 **5.07×** 增至 **19.28×**。

---

## 4.3 跨组集成与系统验收

跨组验收以 2026-12-18 双方实际部署服务完成的五阶段调用为主要证据，E12 共享样例联调与 E13 双向交叉测试补充早期调用记录。四容器教学实验提供本地集成与受控故障恢复的证据。

### 4.3.1 线上跨组调用验收

#### （1）E14 完整五阶段跨服务器联调（2026-12-18，主线结果）
由 A07 发起，依次调用 B07 线上 DRAFT、A07 线上全量/增量检测、B07 线上 MDFixer 与 A07 独立复验，测试项目为 `sample/e13-a07-calibration`（`base=cdc3c998...`，`target=eaf7106a...`），统一追踪号 `trace-f29c1af9368243b7bddcdbe45050fcd3`：

| 阶段 | 任务 ID | 结果摘要 | 关键校验锚点 |
| --- | --- | --- | --- |
| ① B07 DRAFT | `job-57d664208a1b4d81a7ee1b27676a6fee` | `SUCCEEDED`；Dockerfile 经 A07 构建并派生分析镜像 | 镜像 ID `sha256:009f0126...b3bbd62f` |
| ② A07 全量检测 | `job-24a4d176d87746ea968d37cd1191eaa4` | `SUCCEEDED`；生成 `base` 基线 | 输出 `cache.json` |
| ③ A07 增量检测 | `job-35a258a961ed4262ba95d34211e57d65` | `SUCCEEDED`；发现 `MISSING(main.o, policy.h)` | 报告 SHA-256 `22f9154e...f192056`；启用独立全量对照三项相等 |
| ④ B07 MDFixer | `job-f6d005f6e3124b3a99078a359845f552` | `SUCCEEDED`；`accepted=true`（16:43:40–16:43:44 CST） | 消费 `artifact://pair07/job-35a258a9.../report.json`；补丁 SHA-256 `c80b1b85...b9c2188` |
| ⑤ A07 独立复验 | `job-20eeaa3370024ec696bad7a5a2857f46` | `SUCCEEDED`；`MISSING=0`，正常输出 `25`，改宏后不 clean 重建输出 `27` | `main_object_rebuilt=true` |

环境镜像构建完成后从检查点续跑，后续四阶段连续通过，共耗时 **17.6 秒**，计时从环境镜像就绪后开始。[E14 跨服务器联调记录](../../E13-E14/E14/跨服务器联调记录.md)

#### （2）E12 共享样例联调与 E13 双向交叉测试汇总

| 联调批次 | 方向与输入 | 关键任务 ID / `trace_id` | 验收结果 |
| --- | --- | --- | --- |
| **E12 共享样例恢复后联调**（2026-12-02） | A07→B07，`pair07-e12-sample`（`d04d45fe` → `9a2f8e85`） | `trace-ca79000e191c485a9988d7af21cb16a8`（5 阶段全通） | 首次镜像构建超时（>900s）后复用 DRAFT 续跑成功；补丁 SHA-256 `e5532ee1...`；`MISSING=0`，保留 `REDUNDANT(main.o, unused.h)`；离线核验 9 份产物哈希与 3 次 `strace` |
| **E13 正向交叉测试**（2026-12-05 / 12-06） | A07→B07，传感器校准项目 | 首轮 `job-21f29361...`（暴露 Issue #54）；复测 `job-9cd7a985...` | DRAFT 正常通过；MDFixer 复测 `accepted=true`，`25→27` 独立复检通过（详见 5.3 节） |
| **E13 反向交叉测试**（A07 Issue #19） | B07→A07，`Cedar-bog/DevOps-B07`（`0773c286` → `c2260e13`） | 全量 `job-c6d9177d4a074269a166fdfbb16a69f9`；增量 `job-05c9725498dc4fff962a454fa861a66a` | 首次克隆超时后换新幂等键通过；A07 取回并核验 6 份原始产物 SHA-256；增量发现 `MISSING(main.o, policy.h)` |

### 4.3.2 四容器教学集成（补充验收）

2026-12-06，团队按课程手册运行四角色 HTTP/Compose 教学包。该实验在本地四容器中执行，DRAFT 使用已有候选回放。固定样例 `fixed-04` 和组内派生项目 `actual-02` 的五阶段流程均通过，两项成功用例与恢复任务合计核验 **498 项产物 SHA-256**。[教学运行说明](../../E13-E14/E14/运行说明.md)

本地负向测试中，报告字节被修改且请求仍携带原摘要时，MDFixer 包装层以 HTTP `422` 拒绝。受控补丁验证和派生项目的错误补丁拒绝也通过。用例日志及产物见附录 A。

### 4.3.3 故障恢复与负向验收

| 故障/异常类型 | 测试场景与证据 | 实际表现与恢复结果 |
| --- | --- | --- |
| **A07 容器超时与清理** | E12 云端实测：构建 `sleep 5`，预算 `1s` | 终态 `TIMED_OUT`（`EXEC_4002`），对应容器 `a07-{job_id}` 被 `docker rm -f` 清理；随后提交正常任务 `SUCCEEDED`，无残留污染 |
| **A07 幂等与版本拒绝** | E12 云端实测 + 6 项 `unittest` + 12 项 API/编排回归 | 同键同体返回同 `job_id`；同键异体 HTTP `409 IDEMPOTENCY_CONFLICT`；错哈希 HTTP `400 ARTIFACT_HASH_MISMATCH`；错提交 HTTP `400 STALE_REPORT` |
| **B07 MDFixer 负向矩阵** | E13 首轮 `negative/summary.json` | 旧报告 `job-668f9ebb...` → `FAILED / REPAIR_6002`；错哈希 `job-26c4b96d...` → `FAILED / REPAIR_6004`；超时 `job-7916626e...` → `TIMED_OUT / EXEC_4002`；`verify_expected_output=999` → `SUCCEEDED` 但 `accepted=false` |
| **B07 DRAFT 超时与恢复** | E13 首轮 `draft/` 与 `draft-recovery/` | 超时 `job-7b3a0c2c...` → `TIMED_OUT / EXEC_4002`；首次恢复因 GitHub 443 连接超时失败（`job-d34f8b75...`），再次重试 `job-c5e8586f...` → `SUCCEEDED` |
| **线上外部网络波动恢复** | E14 2026-12-18 真实联调 | 过程中出现服务器访问 GitHub 网络不稳定，原始日志保留；网络恢复、环境就绪后从检查点续跑，四阶段 17.6s 连续通过 |
| **四容器超时与重启恢复（教学包）** | `timeout-01` → `draft-restart` → `recovery-01` | `timeout-01`（`job-8b4cf424...`）触发 `DRAFT_TIMED_OUT`（`0.01s`，HTTP 422）；重启 `e14-241250082-draft-1` 后，`recovery-01`（`job-5b0e85df...`）五阶段 `SUCCEEDED` |
| **敏感信息扫描探针** | E13/E14 安全扫描探针 | 注入假 Key 后扫描命中，清理后复扫通过（`probe completed; clean content`） |

### 4.3.4 验收边界与未决发布门禁

依据 `E13-E14/候选发布说明.md` 与 `E13-E14/校验结果.json`：当前 `formal_rc_released=false`（候选待发布）。A07/B07 真实五阶段闭环已验证，但以下边界与条件需在正式发布前逐项确认：
1. **DRAFT 能力边界**：上述联调均使用项目现有 Dockerfile 验证构建，不声称验证了实时 LLM Dockerfile 生成能力。
2. **A07 Issue #19 首次超时**：B07 首次克隆超时原因尚未定位（复测未复现），无对应代码修复 PR，保留失败现场。
3. **正式发布门禁**：教师隐藏测试摘要、最终提交上的必需 CI 绿色回执、完整跨组故障矩阵以及指向实际验收集成提交的最终 Release 标签仍须逐项核对，不能以 Issue 关闭或本地成功替代。

---

## 5.3 跨组集成与交付案例：B07 Issue #54

### 5.3.1 问题背景与触发条件

2026-12-05，A07（241098114）在 E13 交叉测试中使用传感器校准项目 `sample/e13-a07-calibration`（`base=cdc3c998...`，`target=eaf7106a...`）调用 B07 线上 MDFixer 服务。该项目被刻意设计为**头文件宏值与完整程序输出不等**：
- `sensor_reading()` 返回 `20 + 2 = 22`；
- `policy.h` 中 `POLICY_CORRECTION` 初始为 `3`，程序输出 `25`；
- 增量复检将 `POLICY_CORRECTION` 从 `3` 修改为 `5`，此时完整程序预期输出应为 **`27`**（`22 + 5`），而非宏值 `5`。

请求中已显式传入增量检测报告 `artifact://pair07/job-5bf4cf1c2e854b97bfbbe9e57026fd2e/report.json`（SHA-256 `7a0e0889...`）及 `recheck` 参数：`"macro": "POLICY_CORRECTION"`、`"old_value": "3"`、`"new_value": "5"`、`"expected_output": "27"`。

### 5.3.2 故障现象：正确补丁为何被拒绝

线上任务 `job-21f2936130be4ea8bec096513c9ac125`（`trace-e13-a07-d7136b58c56546d09043583601f14864`）提交返回 HTTP 202，最终任务状态为 **`SUCCEEDED`**，但 `output.accepted=false` 且 `git_patch=""`。排查 `output.recheck` 发现：

| 复检子项 | 状态 | 关键输出 |
| --- | :---: | --- |
| `build` | `ok=true` | `make clean && make app` 成功 |
| `test` | `ok=true` | `expected_output="25"`，`observed_output="25"` |
| `detection` | `ok=true` | `no MISSING findings remain; REDUNDANT findings preserved` |
| `incremental` | **`ok=false`** | `rebuilt=true`，`observed_output="27"`，但 **`expected_output="5"`**，报错 **`expected '5', observed '27'`** |

随后使用新幂等键提交的任务 `job-af48b64a95cc402bbdb463a3cd03dd73` 再次稳定复现同一误拒绝。由此可见，MDFixer 内部实际上将头文件宏的新值 `new_value`（`"5"`）错误地当作了完整程序的预期输出 `expected_output`（`"27"`），导致完全正确的补丁被误判并丢弃。

### 5.3.3 双方定位、修复与独立复检

```mermaid
flowchart LR
    T1["2026-12-05 首轮实测<br/>job-21f29361...<br/>SUCCEEDED 但 accepted=false<br/>expected '5', observed '27'"] -->
    T2["2026-12-05 独立对照<br/>job-c9fc6a8e...<br/>应用补丁 c80b1b85...<br/>缺陷为空，输出 25→27"] -->
    T3["2026-12-05 提交缺陷<br/>B07 Issue #54<br/>建议核对 expected_output<br/>参数传递并附独立证据"] -->
    T4["2026-12-05 B07 修复部署与线上复测<br/>提交 9fd05f49... / job-fef4717a...<br/>accepted=true，输出 27<br/>关闭 Issue #54"] -->
    T5["2026-12-06 修复复测<br/>job-9cd7a985...<br/>accepted=true (27=27)<br/>独立 Docker 复检通过"] -->
    T6["2026-12-18 E14 联调<br/>job-f6d005f6... 与<br/>独立复验 job-20eeaa33...<br/>全线通过"]
```

1. **A07 独立对照**：为排除“补丁本身有误”的可能，A07 提取响应中 `rejected_candidates[0].patch`（SHA-256 `c80b1b858fa113c6d6e208ea494f507b9f964f5c6567c684519d295d0b9c2188`），在本地隔离 Docker 副本（`job-c9fc6a8e76bc4cb48115b423b006cd77`）中独立应用：
   - 真实 BuildChecker 全量复检缺陷为空，`actual`/`declared`/`findings` 对照均一致；
   - `make clean && make app && make verify` 输出 `25`；
   - 改宏为 `5` 后不 clean 执行 `make app`，`main.o` 确实重编译，输出 `27`。
2. **提交 Issue 与精准建议**：A07 在 [B07 Issue #54](https://github.com/Cedar-bog/DevOps-B07/issues/54) 中提交了完整脱敏请求、终态响应、原始报告与独立复检压缩包，指出服务端应使用请求中的 `recheck.expected_output` 而非 `new_value`，并建议核对 `service_runner.py` 到 `recheck.run_incremental` 的参数传递（同时严守事实边界：虽观察到类似修复曾出现在已关闭未合并的 PR #52，但不推定线上镜像对应源码提交）。
3. **B07 修复部署与线上复测**。2026-12-05，B07 部署修复提交 `9fd05f49b7dff70560d90b12323ebf4b7aea3305`，使用同一份 A07 样例和原始报告，以新幂等键提交线上复测。任务 `job-fef4717ac3c74d88a86a8cfd0802f999` 返回 `SUCCEEDED` 和 `accepted=true`。修改头文件后触发重建，程序的预期与实际输出均为 `27`，返回补丁的 SHA-256 与 A07 独立复验的候选补丁一致。B07 在复测通过后关闭 Issue。[B07 Issue #54](https://github.com/Cedar-bog/DevOps-B07/issues/54)
4. **A07 线上复测与独立复验**。2026-12-06，A07 以新幂等键提交任务 `job-9cd7a98585e8416fb1c4e1c4099303cc`（`trace-e13-a07-60f73c7e6b02488a86207f69f6c80cbc`），返回 `accepted=true`，`incremental.expected_output` 和 `observed_output` 均为 `"27"`。返回补丁的 SHA-256 与先前被拒补丁一致。A07 在隔离 Docker 副本应用补丁，确认缺失依赖清零，修改头文件后无须 clean 即可重编译 `main.o`，程序输出由 `25` 变为 `27`。2026-12-18 的 E14 五阶段联调再次验证了这条修复链路。[E14 跨服务器联调记录](../../E13-E14/E14/跨服务器联调记录.md)

### 5.3.4 工程启示

1. **区分传输成功与业务接受**：在异步任务 API 中，`status=SUCCEEDED` 仅表示“任务执行流程完成且未崩溃”，绝不能等同于 `output.accepted=true`；编排器与验收脚本必须显式检查业务结果字段。
2. **测试样例应消除数值巧合**：早期简单样例中程序直接打印宏值（如 `1 → 2`），导致 `new_value == expected_output`，从而掩盖了参数错传缺陷。在传感器校准项目中引入偏移量（`20 + 2 + macro`），使宏值 `5` 与预期输出 `27` 分离，第一时间暴露了契约实现偏差。
3. **基于独立证据的跨组协作**：跨组提 Issue 时同时提供“线上复现 `job_id` + 脱敏输入 + 独立环境对照结果 + 补丁 SHA-256”，可将“是谁的锅”的口头争论转化为可快速定位的确定性问题，并在修复后通过新幂等键与 SHA-256 一致性完成闭环验收。

---

## 附录：证据索引与 AI 使用说明（个人部分）

> 注：本附录仅列出 **2.1、2.4、4.1–4.3、5.3** 所对应的证据路径、链接及 AI 使用与核查说明。标注“本地留存”的已保存在本地/验收归档包中。

### 附录 A：章节证据索引

| 对应章节 | 证据路径（相对仓库根目录）或外部链接 | 存储状态 | 关键标识与证明内容 |
| --- | --- | :---: | --- |
| **2.1** | [`A-buildchecker/compose.yaml`](../../A-buildchecker/compose.yaml) | Git 已跟踪 | BuildChecker 容器资源限额与 `SYS_PTRACE` 隔离配置 |
| **2.1** | [`E12/A07接口说明.md`](../../E12/A07接口说明.md) | Git 已跟踪 | A07 服务职责、支持范围、HTTPS 网关与只读前缀说明 |
| **2.1 / 4.3** | `E13-E14/evidence/archive/E14/compose.yaml` | 本地留存 | 四容器教学 Compose 定义（端口 `18081`–`18084` 与健康检查） |
| **2.4** | [`lab/labs/e11e12/api.py`](../../lab/labs/e11e12/api.py) | Git 已跟踪 | API 路由、校验规则、幂等指纹、白名单下载与状态持久化实现 |
| **2.4** | [`E12/241098114/实现与验证报告.md`](../../E12/241098114/实现与验证报告.md) | Git 已跟踪 | 6 项 `unittest`、云端 API 异常/超时/恢复实测与 B07 源码兼容验证 |
| **2.4 / 5.3** | `E13-E14/E13/241098114/20261205/detect/incremental/` | 本地留存 | 任务 `job-5bf4cf1c...` 的请求、HTTP 202、轮询日志、终态与 `report.json` 响应头 |
| **4.1** | [`A-buildchecker/services/buildchecker/Dockerfile`](../../A-buildchecker/services/buildchecker/Dockerfile) | Git 已跟踪 | 运行环境基础镜像 digest、工具链与非 root 用户配置 |
| **4.1** | [`A-buildchecker/fixtures/md-rd/`](../../A-buildchecker/fixtures/md-rd/) | Git 已跟踪 | E6 固定样例源码与含 MD/RD 的 `Makefile` |
| **4.1** | [`E6/E6实验报告.md`](../../E6/E6实验报告.md)、[`E6/C/C-集成验收记录.md`](../../E6/C/C-集成验收记录.md) | Git 已跟踪 | E6 修复前后 `2→0` 结果、镜像 ID 与临时 Dockerfile 说明 |
| **4.1** | `E6/work/e6-c-integrated-before-01/evidence/findings.json` 等 | 本地留存 | 修复前后原始 `findings.json`、`trace/t.15:579`、`make-db.txt:1053` |
| **4.1** | [`demo/README.md`](../../demo/README.md)、[`demo/fix.patch`](../../demo/fix.patch)、[`demo/target/`](../../demo/target/) | Git 已跟踪 | 传感器校准项目样例与修复补丁（`c80b1b85...`） |
| **4.2** | [`E10-E12/B/E10-六场景五次汇总.json`](../../E10-E12/B/E10-六场景五次汇总.json)、[`E10-E12/B/E10-results.csv`](../../E10-E12/B/E10-results.csv) | Git 已跟踪 | B 组 E10 六场景 × 5 次（30 行）原始结果与汇总 |
| **4.2** | [`E10-E12/C/E10-performance-summary.csv`](../../E10-E12/C/E10-performance-summary.csv)、[`E10-E12/C/E10-personal-performance-summary.csv`](../../E10-E12/C/E10-personal-performance-summary.csv) | Git 已跟踪 | C 组 E10 六场景 + 扩展场景中位数耗时与加速比 |
| **4.2** | [`E11/241098114/E11-A实验报告.md`](../../E11/241098114/E11-A实验报告.md) | Git 已跟踪 | E11 跨提交 `strace` 集成、169 文件校验与四类异常拒绝 |
| **4.2** | [`lab/labs/e8e10/lab.py`](../../lab/labs/e8e10/lab.py)、[`lab/labs/e8e10/test_targets.py`](../../lab/labs/e8e10/test_targets.py) | Git 已跟踪 | PR #28（`aa4a4de`）`cache_version=2` 目标级缓存与 10/50/100 benchmark 脚本 |
| **4.2** | [`docs/paper/evidence/4.2-benchmark.txt`] | 本地留存 | 随论文草稿附存 | 10/50/100 目标补跑的终端原始输出与运行环境 |
| **4.3** | [`E13-E14/小组报告.md`](../../E13-E14/小组报告.md)、[`E13-E14/候选发布说明.md`](../../E13-E14/候选发布说明.md)、[`E13-E14/校验结果.json`](../../E13-E14/校验结果.json) | Git 已跟踪 | E13–E14 总结、发布边界与 `formal_rc_released=false` 状态 |
| **4.3** | [`E13-E14/E14/跨服务器联调记录.md`](../../E13-E14/E14/跨服务器联调记录.md) | Git 已跟踪 | 2026-12-18 五阶段真实联调（`trace-f29c1af9...`，17.6s） |
| **4.3** | [`E13-E14/E14/运行说明.md`](../../E13-E14/E14/运行说明.md) | Git 已跟踪 | 2026-12-06 四容器教学集成说明（498 项哈希） |
| **4.3** | [`E10-E12/C/E12-联调记录.md`](../../E10-E12/C/E12-联调记录.md)、[`E10-E12/group-report.md`](../../E10-E12/group-report.md) | Git 已跟踪 | E12 共享样例恢复后联调（`trace-ca79000e...`）与 E10–E12 汇总 |
| **4.3** | `E13-E14/E14/evidence/live-20261218-final/` | 本地留存 | 12 月 18 日 6 份原始证据（含 `resume-result.json`、`program-check.log` 等） |
| **4.3** | `E13-E14/E14/{fixed-04,actual-02,timeout-01,recovery-01}-console.log`、`E13-E14/E14/evidence/c3-tamper/summary.json`、`E13-E14/E14/evidence/c5-actual/summary.json` | 本地留存 | 四容器教学集成日志、超时重启恢复、报告篡改拒绝与错误补丁拒绝证据 |
| **4.3** | `E13-E14/E13/241250082/服务复测/reverse/`、[A07 Issue #19](https://github.com/jkiuiui0058/DevOps-A07/issues/19) | 本地留存 / GitHub | B07→A07 反向调用（`job-c6d9177d...`、`job-05c97254...`）及 6 份产物核验 |
| **5.3** | [B07 Issue #54](https://github.com/Cedar-bog/DevOps-B07/issues/54)、`E13-E14/E13/241098114/ISSUE-MDFixer.md` | GitHub / 本地留存 | 误拒绝复现、B07 修复提交 `9fd05f49...` 与部署后线上复测 `job-fef4717a...` |
| **5.3** | `E13-E14/E13/241098114/20261205/independent/summary.json` | 本地留存 | A07 独立 Docker 对照复检（`job-c9fc6a8e...`） |
| **5.3** | `E13-E14/E13/241250082/服务复测/repair/summary.json` | 本地留存 | 修复后复测（`job-9cd7a985...`，`accepted=true`）与幂等校验 |
| **5.3** | `E13-E14/evidence/archive/E13/241250082/服务复测/repair/normal/terminal/response.json` | 本地归档 | A07 修复后线上任务的原始终态及返回补丁 |
| **5.3** | `E13-E14/evidence/archive/E13/241250082/云机/evidence/independent-02/summary.json` | 本地归档 | A07 修复后独立 Docker 复验、补丁 SHA-256 与 `25→27` 重建结果 |

### 附录 B：AI 使用说明与人工核查记录

本部分论文草稿整理过程中，AI 编程助手用于以下辅助环节：
1. **阶段文档梳理**：跨目录检索 E6、E10–E12、E13–E14 报告、CSV 数据、JSON 证据与 `api.py`/`lab.py`/`test_targets.py` 源码，整理端到端演进脉络。
2. **图表与草稿编写**：依据实际代码与日志绘制 Mermaid 架构图（2.1）、API 交互时序图（2.4）、E10 耗时对比柱状图（4.2）与 Issue #54 时间线（5.3），并起草各节说明文字与证据索引表。
3. **一致性与口径检查**：核对 `job_id`、`trace_id`、SHA-256 与错误码，区分“Git 已跟踪”与“本地留存”证据、区分“12 月 6 日教学四容器（498 项哈希）”与“12 月 18 日真实联调”，并根据人工实测输出回填 10/50/100 多目标 benchmark 耗时与图表。

