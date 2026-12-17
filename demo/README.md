# 本地依赖缺陷演示

在已准备好的 Linux 演示目录（含 `demo/`、`lab/`、`B07/`）逐段复制。每次在临时副本运行，可重复演示。这里直接调用双方代码，不经过线上 API。

## 1. 复现漏编译

讲：“原来是 20＋2＋3＝25，把 `policy.h` 的 3 改成 5 后应该是 27，但 Make 说已经是最新的。”看 **25 → 25（漏编译）→ 27（clean 后）**。断言通过表示成功复现错误。

```bash
bash demo/fixture.sh
```

## 2. 检测与缓存对照

保留 E13 原始样例：运行检测，看唯一缺陷 `MISSING(main.o,policy.h)`、增量与全量对照通过，以及 **base → target 新增头文件，保守全量刷新两个目标**、**target → target 同快照复用两个目标**（`main.o`、`helper.o`）。另在独立临时副本先建立已有但未引用 `policy.h` 的基线，仅将 `main.c` 改为 target 内容；断言 **仅重算 main.o、复用 helper.o**，依赖图、声明图和缺陷均与 target 相同。

```bash
python3 demo/check.py
```

多目标 benchmark（10/50/100 个目标，各三轮冷热扫描，输出耗时中位数及复用/重算数）：

```bash
python3 lab/labs/e8e10/test_targets.py --benchmark
```

API 的 `INCREMENTAL_CHECK` 默认 `input.verify=false`，跳过 strace 全量对照；设为 `true` 才执行全量检查并比较实际依赖、声明依赖和缺陷。`FULL_CHECK` 始终全量检查。`input.build.verify_command` 是独立的运行验证命令，不等同于 `input.verify`；本演示直接调用本地代码，E11 对照仍保留全量复检。

## 3. 自动修复闭环

运行修复入口，预期看重新检测后调用 B07 本地 `generate_patch` 打印 diff（给 `main.o` 补上 `policy.h`），随后自动全量复检为零缺陷并再跑 fixture，确认修改头文件后增量构建即输出 **27**。

```bash
python3 demo/check.py --repair
```

看 **25 → 27 → 27**。对比第一步：这次不 clean 就重新编译了 `main.o`，没有重编 `helper.o`。

**备用历史补丁：** 若自动修复入口不可用，可依次运行 `python3 demo/check.py demo/fix.patch` 和 `bash demo/fixture.sh demo/fix.patch`，分别看零缺陷全量复检和修复后增量输出 27；这是预存补丁验证，不是现场自动生成补丁。

**出处：** 样例取自 A07 `cdc3c99`、`eaf7106`；备用补丁取自 A07 主线 `E13-E14/E13/241250082/服务复测/repair/normal/terminal/response.json` 的 `output.git_patch`。

## 非现场环境准备

提前安装 **python3.11+、make、gcc、strace、git**，确保 `python3` 指向 3.11 或更高版本，并在 A07 仓库根目录执行 `git clone --depth 1 --branch v0.9-rc https://github.com/Cedar-bog/DevOps-B07.git B07`，供修复入口本地调用。
