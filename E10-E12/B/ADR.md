# B 架构决策记录（ADR）

## ADR-B1：边界测试新建独立文件，不修改 A 的测试

- 决策：新增 `test_api_edges.py`，继承 `test_api.ServiceChecks` 复用 harness。
- 理由：保留原作者归属；避免把 A 的用例外扩成「本人重写」；发现回归时归因清晰。
- 代价：需显式屏蔽父类 test 方法避免重复收集（已在文件底部处理）。

## ADR-B2：E11 在 CI 复用教学工具链镜像，而非另建镜像

- 决策：`e11-graph-docker` 复用 `course-e8e10:ci`，以 `--network none --cap-add SYS_PTRACE` 运行 `e11_a.py`。
- 理由：与 E8-E10 同源工具链，减少镜像维护；E11 需要 strace 与真实 gcc/make，教学镜像已具备。
- 代价：CI 需先构建镜像（约分钟级），已加 `needs: contract` 与缓存友好步骤。

## ADR-B3：镜像源参数化，保留校验

- 决策：Dockerfile 用 `ARG DEBIAN_MIRROR/PIP_INDEX_URL` 替换硬编码源，默认仍为清华镜像。
- 理由：此前 Debian 源下载/安装阶段曾致 CI 红灯；参数化允许 CI 或离线环境切换镜像源，同时不改变发行版与签名（`signed-by`）校验，不关闭门禁。

## ADR-B4：B07 产物读取走 capability 前缀

- 决策：继续支持 `/read/<A07_ARTIFACT_TOKEN>/pair07/<job>/<name>` 供 B07 无 Authorization 下载，同时保留 Bearer 的 `/v1/artifacts/...`。
- 理由：B07 现有下载器不能加鉴权头（既有接口说明已写明）；capability 前缀仅含私有 token，不暴露于日志。

## ADR-B5：E10 计时如实保留增量偏慢

- 决策：不剔除小样例中增量耗时高于全量的样本。
- 理由：任务要求如实测量；计时不含完整 clean build，属教学 profile 的已知边界，删除会误导结论。
