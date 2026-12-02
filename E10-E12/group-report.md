# E10-E12 组报告

> 本文件由 B 机械拼接；各章节内容由对应负责人提供，B 不改写他人结论。C 于2026-12-02补充本人实际交付状态；共享样例的真实部署服务五阶段联调恢复后通过。

## A：既有成果引用（于静涵 241098114）

- **E10，PR #14 已合并**：标准六场景各五次 + 个人删除可选间接头文件场景五次，完整 actual/declared/findings 对照与真实 BuildChecker 动态结果；原实验源码 `0b77252…` 加当时快照，不换写为合并 SHA。
- **E11，PR #15 已合并**：受控 C/Make 项目以真实 Git include/body 变化验证实际图进入 EChecker 缓存、增量/全量对照及四类拒绝；受控项目不冒充真实维护项目。
- **E12，PR #16 已合并**：异步 A07 API、持久化/幂等、产物下载、报告转换、部署/环境桥接与编排。
- **交接**：交接材料已合入 main（PR #23）；原始证据子包在 A 本地准备，尚未取得实际接收记录 → **PENDING_PACKET**，不据报告自述写成已复核。
- **跨组**：A07→B07 实际调用配置已私下发送，不等同于 B07 已验证配置或真实五阶段完成。
- 详见 `E10-E12/A/交接清单.md`、`E10-E12/A/组报告引用.md`。

## B：本方验收、CI 与汇总（241250005）

- 基线与分支：见 `source-and-ci.md`。
- 本人 E10 六场景×五次：30 行与全量一致，见 `B/E10-六场景五次汇总.json`。
- 本人 E11 图/增量复核：Docker 内实际运行通过，见 `B/E11-precheck-summary.json`。
- 新增边界回归测试：`lab/labs/e11e12/test_api_edges.py`（6 组）。
- 新增 E11/E12 CI：`.github/workflows/e11e12.yml`；镜像源参数化修复。
- CI：PR #20 全部检查通过（e7 / e8e10 / e11e12-contract / e11-graph-docker），merge `a9ac84c`；main 复跑全绿。
- 详见 `B/个人报告.md`。

## C：真实对接与复验

基于 `a9ac84c89ae86e3cde085885c938aaf43d32fb71` 执行实验，新增阶段提交 `7f64daead89421db82f4d8f0ef6c166fcfd6a729` 已推送，五项CI通过；截至本次查询未创建PR或合入main。

- **E10**：标准六类变化各五次，共30组；另做二级头文件include替换场景五次。独立预期、增量/全量完整图及发现一致，个人测试与原套件云端17项通过。本地复核70份JSON、35行CSV与统计；真实BuildChecker对象投影无MD，仅保留RD。
- **E11**：复用A的集成入口完成两正向场景与四项拒绝检查。本地核验169项文件哈希、重新解析四次完整strace；C只认领运行、个人验证与本地复核，不认领公共框架开发。
- **共享输入**：发布 `jkiuiui0058/pair07-e12-sample`，base=`d04d45fec4ed919eee6fef98a46449bb3083cbcc`，target=`9a2f8e85d7877cc439ea4a0634b4fb6982c8abe4`。输入为课程生成的共享样例。
- **A07预检**：新增仓库allowlist后，全量任务 `job-3b9945c745d5411fa012d7f97069730a`、增量任务 `job-b8cc0ffa745e4605b9f0390afef57323` 成功，本轮报告字节哈希与元数据一致。
- **跨组失败**：真实B07 REPAIR任务 `job-87386ada9bcc46feb79b3678d37eb81b` 返回FAILED/REPAIR_6001，消息为report artifact not found。与仓库resolver对照为未解析到可读取产物的配置问题，该项为早期历史失败，本轮重部署后已成功读取新报告并生成补丁。
- **交付**：[个人报告](C/个人报告.md)、[ADR](C/ADR.md)、[AI_USAGE](C/AI_USAGE.md)、[证据索引](C/证据索引.md)、[离线核验结果](C/verification-summary.json)。原始包保持gitignored，不包含凭据。新增独立C测试工作流，未修改B工作流。

- **E12恢复后通过**：统一trace=`trace-ca79000e191c485a9988d7af21cb16a8`，DRAFT、全量、增量、修复及A07独立Docker复检均有原始证据；首次镜像构建超时保留，复用成功DRAFT续跑。最终MISSING=0，保留REDUNDANT unused.h。离线核验九份产物哈希、重解析三次完整strace。详情见[C联调记录](C/E12-联调记录.md)和[本轮核验](C/E12-verification-summary.json)。B07记录头变化输出2通过；A07独立普通功能断言输出1通过，不混同两边验证范围。
