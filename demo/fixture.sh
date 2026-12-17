#!/usr/bin/env bash
# base / target 分别逐字复用 cdc3c99 / eaf7106 的构建与源码。
set -euo pipefail
if (( $# > 1 )); then
    echo "用法：bash demo/fixture.sh [补丁路径]" >&2
    exit 2
fi
demo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
patch=
if (( $# == 1 )); then
    patch=$(cd -- "$(dirname -- "$1")" && pwd)/$(basename -- "$1")
    test -f "$patch" || { echo "补丁不存在：$patch" >&2; exit 2; }
fi
work=$(mktemp -d "${TMPDIR:-/tmp}/a07-fixture.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
echo "临时目录：$work（退出自动清理）"
cp -R -- "$demo/target" "$work/target"
cd -- "$work/target"
run() {
    printf '+ '; printf '%q ' "$@"; printf '\n'
    "$@"
}
assert_output() {
    local actual
    actual=$(./app)
    echo "断言 ./app：期望 $1，实际 $actual"
    test "$actual" = "$1"
}
if [[ -n "$patch" ]]; then
    # 标准 git diff 补丁，路径相对于样例项目根（如 a/Makefile）。
    run git apply --check "$patch"
    run git apply "$patch"
fi
run make clean
run make app
assert_output 25
# 跨过低分辨率文件系统的时间戳边界，避免偶然漏编译。
sleep 1
run sed -i 's/^#define POLICY_CORRECTION 3$/#define POLICY_CORRECTION 5/' policy.h
run grep -qx '#define POLICY_CORRECTION 5' policy.h
run make app
if [[ -n "$patch" ]]; then
    assert_output 27
else
    assert_output 25
fi
run make clean
run make app
assert_output 27
echo '全部断言通过'
