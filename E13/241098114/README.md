# A07 → B07：E13 第一轮部署服务交叉测试

执行人：A07 / 于静涵 / 241098114。日期：2026-12-05。

**结论：DRAFT 已有 Dockerfile 的构建验证成功；MDFixer 正常修复路径存在可重复的正确补丁误拒绝。E13 门禁尚未通过。**

- [项目输入分支](https://github.com/jkiuiui0058/DevOps-A07/tree/sample/e13-a07-calibration)
- [本测试交付分支](https://github.com/jkiuiui0058/DevOps-A07/tree/test/e13-b07-241098114)
- [B07 缺陷 Issue #54](https://github.com/Cedar-bog/DevOps-B07/issues/54)
- [完整交换清单](exchange.json) · [缺陷复现说明](ISSUE-MDFixer.md)

## 项目和当次检测输入

A07 自行维护的传感器校准课程项目，采用两个 C 源文件、局部头文件及显式 Make 规则。
原始读数 20，加传感器偏移 2；target 新增策略修正 3，并故意遗漏其 Make 依赖。
这是在课程支持范围内编写的项目，不冒充外部开源基准。

| 输入 | 固定值与实测 |
|---|---|
| base | `cdc3c99870aeee0578cbd98302a5acca67869ba6`，输出 22，报告无缺陷 |
| target | `eaf7106a66068044d9b42d7fc199f5c24673e632`，输出 25，唯一缺陷 `MISSING(main.o, policy.h)` |
| A07 本轮全量任务 | `job-6b15a67c5ab749ac9762278d173a0b66`，部署服务 SUCCEEDED |
| A07 本轮增量任务 | `job-5bf4cf1c2e854b97bfbbe9e57026fd2e`，部署服务 SUCCEEDED，消费上述全量缓存 |
| 报告 SHA256 | `7a0e0889b8e4fd4f72e1157c0984efbc349f92a519d08fe8727a395cd7485ca5` |
| 修复后重建输入 | `policy.h` 的 `POLICY_CORRECTION` 从 3 改为 5；不 clean 重建后应输出 27 |

本次重新调用 A07 服务生成报告，再调用 B07 已部署服务；没有用历史共享样例报告代替。
两次 A07 任务的报告、缓存和完整动态证据包共六份产物均下载并核对服务元数据 SHA256。

## 实测结果

所有请求文件均不包含认证头；响应、HTTP 状态、轮询和失败记录保存在 `20261205/`。

| 检查 | 实测及判断 | 证据 |
|---|---|---|
| 两服务健康与认证 | 两服务未认证 401、认证后 200，自报版本 0.1.0 | [probe](20261205/probe/summary.json) |
| DRAFT 正常构建验证 | `job-c00e378e8355421d84ddb21a443c8cb8`，SUCCEEDED；真实构建并运行输出 25 | [draft/normal](20261205/draft/normal/terminal/response.json) |
| MDFixer 正常修复 | `job-21f2936130be4ea8bec096513c9ac125`，任务完成但 accepted=false；把预期 27 错当成 5 | [repair/normal](20261205/repair/normal/terminal/response.json) |
| C2：提交不匹配 | 合法 base 提交配真实 target 报告，被 `REPAIR_6002 / STALE_REPORT` 拒绝 | [stale](20261205/negative/stale/terminal/response.json) |
| C3 子检查：哈希不匹配 | 保留真实报告 URI，给出错误 SHA256，被 `REPAIR_6004` 拒绝 | [hash](20261205/negative/hash/terminal/response.json) |
| C4 子检查：短时限 | 两服务设置 1 秒时限，均为 TIMED_OUT / EXEC_4002，发生在 Git 克隆阶段 | [DRAFT](20261205/draft/timeout/terminal/response.json) · [MDFixer](20261205/negative/timeout/terminal/response.json) |
| 验证失败拒绝候选 | 故意把普通程序预期设为 999，实际 25，accepted=false，不返回已接受补丁 | [verify-reject](20261205/negative/verify-reject/terminal/response.json) |
| C7 子检查：失败后再执行 | DRAFT 首次恢复任务因连接 GitHub 失败；新键复测成功。MDFixer 可继续执行，但仍误拒绝正确补丁 | [首次恢复失败](20261205/draft/recovery/terminal/response.json) · [DRAFT 恢复成功](20261205/draft-recovery/recovery/terminal/response.json) · [MDFixer 再现](20261205/negative/recovery/terminal/response.json) |
| C8：幂等 | 两服务完全相同请求复用原 job_id；同键改提交均返回 409 / IDEMPOTENCY_CONFLICT | [MDFixer](20261205/repair/summary.json) · [DRAFT](20261205/draft/summary.json) |
| 正确补丁独立对照 | A07 Docker worker 应用 B07 拒绝的同一候选，缺陷清零，图对照一致，真实不 clean 重建输出 25→27 | [independent](20261205/independent/summary.json) |

### 已确认缺陷

请求明确传入 `recheck.expected_output="27"`；服务实际观察到 27，却在增量验证中使用
`new_value="5"` 作为预期，返回 `expected '5', observed '27'` 并拒绝正确补丁。
另一新键任务 `job-af48b64a95cc402bbdb463a3cd03dd73` 再次复现。
独立对照说明补丁本身有效。详见 [Issue #54](https://github.com/Cedar-bog/DevOps-B07/issues/54)。

任务的 `SUCCEEDED` 仅表示服务执行完毕，不能覆盖 `accepted=false`；本轮正常修复判为失败。

### 测试边界与保留现场

- DRAFT 使用项目现有 Dockerfile、`max_iterations=1`；必需的 LLM 请求头是不可用的惰性测试配置。
  该路径按实现不会调用模型；本轮没有验证模型生成 Dockerfile 或模型自动修复能力。
- C3 本轮验证的是错误摘要拒绝，未完成“改报告副本字节、保留旧摘要”的完整场景。
- C4 超时实际发生在克隆阶段；未观察 B07 主机进程或构建容器，不能据此声称构建进程清理门禁通过。
- 验证失败拒绝候选不等同于 C5 的坏补丁注入和源仓库前后不变性验证；C5、C6 尚未完整执行。
- C7 仅证实后续任务仍可执行；未穷尽进程、端口、目录和产物串扰检查。
- 本机轮询曾发生连接错误，原始 `transport.json`、`transport-events.json` 保留；恢复查询的是原 job_id。
  DRAFT 恢复任务的 GitHub 连接失败也保留，没有覆盖成成功。
- A07 独立复检最初的附加验证因容器用户权限失败；修正本方命令后换全新目录重跑。
  这不计为 B07 缺陷，也不把本地独立复检冒称 B07 线上修复成功。

## 证据目录与复查

```text
20261205/
  probe/                    两服务健康与认证
  detect/                   A07 当次全量/增量请求、报告、缓存和动态原始包
  repair/                   B07 正常修复及幂等检查
  negative/                 旧提交、摘要、超时、验证拒绝、后续执行
  draft/                    DRAFT 正常、超时、首次恢复失败及幂等
  draft-recovery/           DRAFT 新键恢复成功
  independent/              正确候选的 A07 独立复检
  independent-recheck.tar.gz 独立复检传回原始包
  verification-summary.json 离线校验及逐文件哈希
```

从本组仓库根目录运行：

```sh
python lab/labs/e13/verify_evidence.py
```

离线脚本校验六份原始产物摘要、输入报告关联、实际拒绝、幂等、失败恢复和独立补丁对照。
`evidence_consistent=true` 只表示上述证据相互一致；`e13_gate_passed=false` 明确保留。
提交前另用本地私有凭据的实际值扫描证据、脚本及压缩包内容，未发现其被复制到交付文件。

## 交给 B07 的下一步

请根据 Issue #54 修复并部署，用本轮相同项目、同一报告、新幂等键复测。
预期 `accepted=true`、返回正确补丁、按请求中的 27 验证增量输出。
修复 PR、部署复测和双方签收尚待完成；本分支为第一轮结果交付。
