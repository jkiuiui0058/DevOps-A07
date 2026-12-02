"""Create a PRIVATE B07 handoff document; never print credentials to the terminal."""
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True)
    parser.add_argument('--credentials', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    base = args.url.rstrip('/')
    parsed = urlsplit(base)
    if parsed.scheme != 'https' or not parsed.netloc or parsed.username or parsed.query or parsed.fragment:
        parser.error('Use an HTTPS base URL without credentials/query/fragment')
    private = json.loads(args.credentials.read_text())
    control, reader = private['A07_API_TOKEN'], private['A07_ARTIFACT_TOKEN']
    text = f'''# A07 给 B07 的实际调用方式（含凭据，仅配对组私下使用，不提交 Git）

## 地址与认证

服务地址：`{base}`。HTTPS 使用公开受信任证书，不需要 SSH 转发或跳过证书校验。

```bash
export A07_URL='{base}'
export A07_API_TOKEN='{control}'
curl -fsS "$A07_URL/health"
curl -fsS -H "Authorization: Bearer $A07_API_TOKEN" "$A07_URL/v1/jobs/<job_id>"
```

## 检测接口

- `POST /v1/full-check-jobs`：全量检测。
- `POST /v1/incremental-check-jobs`：消费基线的增量检测。
- `GET /v1/jobs/{{job_id}}`：查询。
- `GET /v1/artifacts/pair07/{{job_id}}/{{file}}`：下载，需 Bearer；响应 `X-Artifact-Sha256`。

请求使用 schema_version=1.0，格式见 A07 仓库 `E12/A07接口说明.md`。提交返回 202；失败/超时要检查 status/error，不能当作成功。

当前支持仓库根目录 main.c/helper.c、显式 main.o/helper.o/app 规则与 make clean/make app。分析镜像可用 `course-e11:241098114-20261128-01`；新增项目 URL 请由 A07 加入 allowlist。两个课程仓库本身不是该小项目；原 smoke 临时 Git URL 已失效，不能当正式联调输入。

## MDFixer 下载 A07 报告的配置

将 MDFixer 的环境变量或启动参数配置为：

```bash
export MDFIXER_ARTIFACT_BASE_URL='{base}/read/{reader}'
# 对应启动参数：--artifact-base-url "$MDFIXER_ARTIFACT_BASE_URL"
```

该地址是私有只读访问能力，不要写到公开请求/日志或提交 Git。MDFixer 按现有实现追加 pair/job/file，无需改下载代码。

修复请求的 md_report_uri 保持 `artifact://pair07/<本轮增量job_id>/report.json`，md_report_sha256 直接取该任务返回的 report.json.sha256。不要把私有下载地址直接填入 md_report_uri。

## 已验证与待联调

已从外网通过 health、鉴权、历史成功任务查询、报告下载和哈希核对；使用 B07 指定源码生成补丁与 A07 复检通过。B07 线上读取配置及真实 DRAFT→检测→修复全流程仍需实际运行，不据此宣称 E12 验收完成。
'''
    with args.out.open('x', encoding='utf-8') as output:
        output.write(text)
    print('Private handoff document created; share only with B07, not Git.')


if __name__ == '__main__':
    main()
