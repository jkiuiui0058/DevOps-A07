## E13 交叉测试：MDFixer 将头文件宏值误作程序预期输出，拒绝正确补丁

执行方 A07 / 241098114，2026-12-05 调用 B07 已部署 MDFixer 复现。

### 输入

- [A07 项目分支](https://github.com/jkiuiui0058/DevOps-A07/tree/sample/e13-a07-calibration)
- base：`cdc3c99870aeee0578cbd98302a5acca67869ba6`
- target：`eaf7106a66068044d9b42d7fc199f5c24673e632`
- A07 当次增量报告：`artifact://pair07/job-5bf4cf1c2e854b97bfbbe9e57026fd2e/report.json`
- 报告 SHA256：`7a0e0889b8e4fd4f72e1157c0984efbc349f92a519d08fe8727a395cd7485ca5`
- 唯一缺陷：`MISSING(main.o, policy.h)`。
- 原程序输出 `25`；`policy.h` 中 `POLICY_CORRECTION` 从 `3` 改为 `5` 后，预期输出为 `27`。
- 请求明确传入 `recheck.expected_output="27"`，宏值与完整程序输出不同。

### 实测

线上任务 `job-21f2936130be4ea8bec096513c9ac125`，trace=`trace-e13-a07-d7136b58c56546d09043583601f14864`。

- POST 返回 202，任务最终为 `SUCCEEDED`，但 `output.accepted=false`、`git_patch=""`；不能把任务完成当作修复通过。
- 构建、原程序输出 `25`、头文件变更后的重建、缺失依赖消除均通过。
- 增量复检实际 `observed_output="27"`，服务却记录 `expected_output="5"`。
- 拒绝原因为 `expected '5', observed '27'`。
- 后续新键任务 `job-af48b64a95cc402bbdb463a3cd03dd73` 再次出现同一误拒绝。

### 独立对照

A07 在自己的 Docker 测试副本应用 B07 返回的**同一候选补丁**：

- 真实 BuildChecker 复检缺陷为空，actual/declared/findings 对照均一致。
- `make clean && make app && make verify` 通过，输出 `25`。
- 将宏从 `3` 改为 `5` 后，不 clean 执行 `make app`，`main.o` 确实重建，输出 `27`。
- 补丁 SHA256：`c80b1b858fa113c6d6e208ea494f507b9f964f5c6567c684519d295d0b9c2188`。

### 预期与建议核对位置

应使用请求中的 `recheck.expected_output` 验证完整程序输出，而不是假设它等于 `new_value`。
核对 `service_runner.py` 到 `recheck.run_incremental` 的参数传递。
观察到此类修复曾出现在已关闭未合并的 PR #52；本次以线上实测为准，不推定运行镜像对应哪个源码提交。

### 可复查材料

[测试交付分支](https://github.com/jkiuiui0058/DevOps-A07/tree/test/e13-b07-241098114/E13/241098114)：

- `20261205/repair/normal/submit/request.json`：完整请求，无认证头。
- `20261205/repair/normal/terminal/response.json`：完整终态和被拒绝候选补丁。
- `20261205/detect/incremental/report/report.json`：当次原始报告字节。
- `20261205/independent/summary.json`：A07 独立 Docker 复检与 25→27 重建结果。
- `20261205/independent-recheck.tar.gz`：独立复检动态原始证据。

请修复并部署后，用同一项目、同一报告和新的幂等键复测；预期 `accepted=true`、返回该正确补丁、增量输出为 `27`。
