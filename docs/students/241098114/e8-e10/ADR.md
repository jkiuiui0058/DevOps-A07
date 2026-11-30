# 决策记录：保留参考算法，补充 E8/E9 及 E10 独立验证

- E8/E9历史记录日期：2026-11-18；E10结果更新：2026-11-27（本次本地工具核对2026-11-27T01:53:44+08:00）
- 归属：于静涵，241098114，鼓楼校区，A07 / A轨道
- 状态：E8/E9历史事实不变；本轮E10的12测试、标准30组/60JSON、个人5组/10JSON、最终BuildChecker与独立校验通过。用户现已明确授权本轮个人分支提交、推送和查询CI；本文为提交前定稿，尚无本轮新CI结果，后续以新提交SHA对应的Actions记录为准。
- E8/E9实验基础：`fb9d9a86035a3edba3987ea34a9c29f5de62b374`加当时未提交差异，保持原证据身份
- E10新基础：`0b77252435f7edaf8ef2335eac3b7fe664d14031`加本轮未提交测试；个人分支为`student/241098114/e8-e10`，新快照与摘要见下文，不归因于新commit

## 背景与约束

正式 E8 A 手册要求加入间接头文件包含、独立列出新增依赖并验证全量图；E9 A 手册允许增加头文件间接 include 变化场景并断言旧图失效。每阶段应有个人测试或实现改动及独立预期，不能仅运行参考代码或重复组员成果。

当前 `lab/labs/e8e10/lab.py:48–74` 的 `scan()` 已构造包含全部顶层 C/头文件预处理指令、Make配方、CFLAGS与编译器身份的 key。key 相同可复用历史实际图；否则按对象目标用 GCC `-MM` 采集。每次重新解析声明、计算 findings，并以完整三元组计算 added/resolved。

不覆盖原包与组员测试，不为完成任务而改动已满足场景的生产算法。用户已确认鼓楼校区；先前E8/E9提交推送与CI已完成。E10实验与记录完成后，用户明确回复“那你尝试推送呗”，授权本轮只提交个人测试和三份文档、推送本人分支并检查CI；不创建PR或合并。

## 选择与替代方案

### 采用：只加两个具有独立精确预期的测试

1. E8：共享 config.h 的 main.o/helper.o，在该头文件新增 include extra.h，验证两个消费者各新增一项 MD、旧图失效和全量对照。
2. E9：提前声明 extra.h，头文件只切换 `#if 0 → #if 1`，验证间接依赖生效、原 RD extra.h 消除、旧图失效和全量对照。

代码位置：`lab/labs/e8e10/test_profile.py:106–152` 与 `155–201`（当前工作区行号，以最终diff为准）。生产 `lab.py` 不改。完整字面量边集、发现集合及 added/resolved 预期见同目录个人报告；不能只用增量等于全量作为正确性依据。

### 暂不采用：受影响目标精确刷新

该方案属于手册允许的实现扩展，但需引入目标级失效分析与更多边界验证。本次两个输入可由现有保守策略正确处理，没有证据表明需要修改算法才能完成任务，故不增加该复杂度。

### 不采用：照搬已有无条件 include 或参数变化用例

现有组员已覆盖单消费者无条件间接 include 的新增/删除，另一个已获取分支还覆盖优化参数改变及回退复用。本次分别检查多消费者的新增边和条件守卫导致的 RD 消除，不把他人的工作当作本人新增。

## 缓存失效与配置身份绑定

- 普通函数体变化可能保留 key，从而复用实际依赖图；这不代表 Make 无须重编译。
- 任一预处理指令变化，包括条件守卫变化，都会使全局 key 失配。
- 配方、允许的 flags 和编译器版本首行参与 key；实际运行仍须绑定镜像ID与工具链记录。
- 仅声明变化不必失效实际图，但必须用当前声明重算 MD/RD。
- JSON 中 commit 为样例内部 HEAD；外层学生源码 SHA、工作区差异/摘要另行记录。未提交新测试不能仅由旧 HEAD 标识。

## 代价与覆盖范围

全局 key 会保守刷新两个目标，即便只有一个真实消费者受影响；本次预期不能写为目标级精确刷新。适用范围仍为参考实现支持的顶层 C/头文件、两个对象目标、简单显式 Make 规则与受限 flags，不宣称覆盖复杂隐式规则、任意编译命令或完整论文工具。

全量对照 `scan(project)` 与增量共享 GCC采集路径，因此还需独立字面量预期。E8 标准路线单独保留真实 BuildChecker 的 strace/Make数据库原始证据，不能用两次 GCC扫描代替。

## 验证命令与实际证据

实际在隔离Linux容器的`/course`工作目录执行以下测试入口，挂载的是32文件源码快照中的`lab/`：

```text
python3 -m unittest discover -s labs/e8e10 -p test_profile.py -v
```

实际`Ran 11 tests in 0.638s`、`OK`，退出0。四条独立路线也均退出0：标准E8真实BuildChecker为SUCCEEDED并复用两目标；标准E9验证真实C1重编译、C2刷新与新增MD、C3复用与两项MD消除；shared新增两个MD extra.h，conditional消除一个RD extra.h，均通过独立字面量断言与增量/全量actual、declared、findings核对。

本地证据目录为`lab/work/e8e9-run-20261118T110226Z/`，归档为其中`e8e9-evidence-20261118T110226Z.tar.gz`，SHA256为`dd491a7d7142d7262008bbb2e68a50e7be072b82cce5cbbd22a9962947d24bd0`。下载校验记录确认321个manifest文件逐项一致、四个内部Git历史完整，归档总计323文件。归档内`run_steps.py`是实际断言源，`execute.sh`记录真实执行策略；四OUT为`evidence/e8/`、`evidence/e9/`、`evidence/shared/`、`evidence/conditional/`。可移植复现命令、身份摘要、工具链、trace锚点及原始日志路径见同目录个人报告第6节。

镜像tag：`course-e8e10:241098114-e8e9-20261118T105942Z`；实际按ID `sha256:85d6075e4cb59b4dff702293a15457aa56d02c7b59722347bee776c6bcb93048`运行。环境为Linux 6.8.0-136-generic x86_64、Python3.13.14、GCC14.2.0、Git2.47.3、Make4.4.1、strace6.13。E9脚本使用时间戳间隔，内部历史未被归档排除。

上述E8/E9受检`test_profile.py` SHA256为`4bfdbb1b0b7593469cca30c8a71a3f014c9e48530d40ca992ea131677806c90a`；历史差异摘要为`354a5dbe2328eee7a5a1cb02c96b57aa50a83d1541544a009a099544df3aee64`。当时实验外层副本初始化但无commit；fixture内部commit是实验所需，不是学生贡献提交。随后E8/E9提交`0b77252435f7edaf8ef2335eac3b7fe664d14031`已推送；其LF规范化测试文件SHA256为`fb73fd9574937d01d8b2bf884d55f33a3de5e785c7a2b326204948ea8fcdb449`，与原实验文件仅CRLF/LF差异。旧两次CI（44307114227、44307113906）success只绑定该提交，不覆盖本轮E10新增测试；E10通过依据为下文独立容器证据，新文件摘要已另记，用户仍需理解核对。

提交前fetch发现远端main推进到`b4958a6`，增加3个提交并合入另一成员4项测试。与本人追加位置相邻，后续整合可能出现文本冲突；本轮不自动merge/rebase，不改变已验证测试内容。测试文件及证据归档哈希再次核对一致。

## E10补充决策与实际验证（2026-11-27）

### 选择与完整预期

保留`scan()`；实现lane已新增一个个人文件删除测试，实验lane已记录标准30组和个人5组。个人准备状态只把config.h改为`#if __has_include("extra.h")`保护的include，采集历史（实际文件名personal/baseline.json）后只删除extra.h，其余输入保持原字节。实际GCC支持，删除后扫描成功，字节保持检查通过。

- 删除前actual：main.o=[config.h,extra.h,main.c]，helper.o=[helper.c]。
- 删除后actual：main.o=[config.h,main.c]，helper.o=[helper.c]。
- 前后declared：main.o=[main.c,unused.h]，helper.o=[helper.c]。
- 删除前findings：MD(main.o,config.h)、MD(main.o,extra.h)、RD(main.o,unused.h)。
- 删除后findings：MD(main.o,config.h)、RD(main.o,unused.h)。
- 每次added=[]，resolved=[[MISSING,main.o,extra.h]]，reused=[]，refreshed=[main.o,helper.o]；key因文件集合移除extra.h而变化。

选择理由：区别于此前修改include文本或条件常量的用例，直接验证文件集合变化也必须失效；可选包含保护使“删除已用头文件”不必退化为编译失败。文件名集合已进入全局key，实际五次均满足精确图、发现、key及缓存预期，无需修改生产算法；未通过改预期迁就结果。

### 测量与证据策略

标准六类按手册累计变化，每类五次固定同一old，60份原始JSON、30行results.csv、六类汇总及performance-summary；unchanged/body/declaration复用，include/flags/header保守刷新。个人五次也固定同一before，额外10份JSON与5行CSV、统计独立保存，不污染标准gate的rows=30。

实际每次先核对字面量图/发现，再做增量/全量actual、declared、findings完整对照，35组全部通过。标准结束后真实BuildChecker的对象actual/declared投影及发现均与GCC一致，status=SUCCEEDED，无MD、仅RD main.o unused.h。最后写入标准gate A/true/30和个人gate A/true/5，不将个人5组混入标准30行。

每类报告median(inc)、median(full)、inc min/max及median(full)/median(inc)，scan计时不含输出与最终clean build。本次复用类中位数比为unchanged 6.121373、body 6.407578、declaration 6.404694；刷新类include 1.006772、flags 1.007108、header 1.000489，接近1。个人增量/全量中位数15.792366/16.116891ms，比值1.020549，增量范围15.246149—16.720076ms。逐次较慢样本仍保留，不推断所有输入都加速；完整七类表与原始CSV位置见个人报告8.4节。

### 同步、身份和时钟

安全fetch后本人tracking不变；main为b4958a6，与本人分叉1/3，仅组员文档/测试变化。本轮不强行merge/rebase、不切main，不碰未跟踪DevOps_E11_E12/。本轮新基础0b77252及dirty快照与旧fb9d9a8实验分开记录；无新外层提交推送。

实际采集本地时间2026-11-27T01:34:33.193611+08:00，执行环境01:35:19+08:00，容器2026-11-26T17:35:20.251301+00:00。目录20261126T173432Z采用UTC，与本地跨日一致，不是时钟异常。初稿核对01:22和结果更新核对01:53是另外时点；不补造精确实验结束时间。旧20261118标识及E8/E9身份保持不变。

### 真实结果与证据身份

`lab/work/e10-20261126T173432Z/`为本地证据根，原始文件在其`evidence/`，独立结果为`independent-verification.json`。12单元测试0.748s、OK、退出0；执行脚本`evidence/experiment.py`的measure循环固定同old，35行CSV和70份逐次JSON均独立核对与重算，336项归档清单哈希通过。实际原始命令为容器内`python3 -u /evidence/experiment.py`，源码及/app只读映射，禁网、SYS_PTRACE、2CPU/1GiB/256进程。完整可移植命令见个人报告8.7节，不复制运行主机个人路径。

镜像实际复用ID `sha256:85d6075e4cb59b4dff702293a15457aa56d02c7b59722347bee776c6bcb93048`，工具日志为Python3.13.14、GCC14.2.0、Make4.4.1、Git2.47.3、strace6.13。标准项目最终HEAD `c365ffab6fa018097776d3615f9980d87ace4d03`，个人`ca9352c0739542e4bae53c2a1cc82488b5f0340f`，两份完整内部历史均通过git fsck，未当作外层学生提交。

E10新SHA256：测试文件`5029b09e3ee0af64d224896088d90916ded3bcfa4085a3c891f8d1a2e3554cb5`；lab.py `345b10b9a79ce1069a5ed76af6202526b1f91899e37f37c6200c1f23e3ae05c8`；experiment.py `2cd931dfc8f17fbd9ee855f6aecd3ddc7725567b54f956df24a3f83955e564de`；dirty.diff `c862cd2d8b59023970fb0fb6e9c395141a7cb7018e1ad1532945b019ccaf15c4`。原始`evidence.tar.gz` SHA256为`888db746563662c48624973b76e325a6fe653eba72616b83db7ce318ba8f67d7`。不覆盖旧E8/E9的base/差异/哈希。

### 非实验失败、恢复与未完成项

首次tar因目录变动退出1，实验退出0，随后按固定文件清单重打包通过，未重跑实验；日志留存于evidence/steps/packaging-attempt1.log和packaging-recovery.log。首次独立验收因SYS_PTRACE与Docker inspect的CAP_SYS_PTRACE名称形式不一致断言失败，仅修正验收脚本后通过，未修改实验及数据；verification-attempt1.log和verification-command.log保留恢复过程。不能把这些说成实验从未发生非实验失败，也不能误报为实验逻辑失败。

本次提交前定稿时E10尚无新CI结果；旧CI只绑定0b77252，不能验收新增测试。用户已授权本轮提交推送及查询CI，实际新SHA、推送和CI结果以Git/Actions记录为准，不在本文预填成功。用户仍需理解核对；原始证据归档保持实验时身份，未办理平台交付或创建PR。

## 来源

正式包 `DevOps_E8_E10/02_操作手册/8_E8_A组.md` 第8—9节、`9_E9_A组.md` 第11—12节、`08_个人测试编写示例.md`、`07_提交与排错.md`；结构依据 `04_模板/ADR.md`。

E10新增依据：`02_操作手册/10_E10_A组.md`第1—15节，尤其第11节计时、第14节个人变化五次及第15节提交范围。
