# E12：A 组服务与跨组流程

## 文件

- `lab/labs/e11e12/api.py`：异步检测 API、持久化、幂等与产物下载。
- `worker.py`：容器内的全量/增量检测、B07 报告适配及补丁复检。
- `deploy.py`：个人目录部署入口，生成私有凭据，保存服务 PID/日志。
- `https_gateway.py`：独立 HTTPS 网关、IP 证书申请及续期；`verify_https.py` 验证真实外网 TLS/鉴权下载。
- `export_handoff.py`：从私有凭据生成仅供配对组传递的实际调用资料，不输出凭据到终端。
- `orchestrate.py`：DRAFT → A全量 → A增量 → MDFixer → A独立复检。
- `test_api.py`、`test_orchestrate.py`：HTTP 契约及受控五阶段串联测试。
- `cloud_smoke.py`：真实 HTTP/Git/Docker/strace 场景验证。
- `compat_check.py`：使用指定 B 组源码生成真实补丁，再做 A 组真实复检；不冒充已部署 B 服务联调。
- [A07接口说明](A07接口说明.md)：交给 B 组的无凭据接口文档。

## 自测

在仓库根目录执行，只依赖 Python 标准库：

```bash
python -m unittest discover -s lab/labs/e11e12 -p 'test_*.py' -v
```

六项测试包括真实本地 HTTP 请求，以及受控客户端的五阶段线路验证。受控客户端不代表真实跨组成功。

Linux Docker 主机上的真实验证（使用新目录和可用的个人工具链镜像）：

```bash
python3 lab/labs/e11e12/cloud_smoke.py \
  --out lab/work/e12-smoke-NEW --image '<个人分析镜像>'
```

该脚本启动个人 loopback API 并保留运行；临时 Git HTTP 服务在验证后关闭，所以生成的 fixture URL 仅用于该次运行，不是 B 组联调仓库地址。应另行约定/发布双方可克隆的项目及完整提交。

## 正式部署

```bash
python3 lab/labs/e11e12/deploy.py \
  --runtime lab/work/e12-service-NEW \
  --image '<个人分析镜像>' \
  --repo 'https://github.com/<owner>/<支持的项目>.git'
```

默认 127.0.0.1:18087。runtime/credentials.json 权限 0600，包含控制 token 与产物读取 token；不提交、不复制到公共文档。服务日志及 service.pid 在同目录。停止时只处理该文件记录的本人服务进程，不能停止共享 Docker daemon 或其他人的服务。恢复服务时可直接用 api.py 指向原 jobs 目录并从私有文件加载环境变量。

### 公网 HTTPS 入口

当个人主机 80/443 空闲且安全组已放行时，可以在个人目录启动独立网关：

```bash
python3 lab/labs/e11e12/https_gateway.py deploy \
  --runtime lab/work/e12-https-NEW --ip '<服务公网IPv4>' \
  --certbot-image '<个人Certbot镜像标签>' --nginx-image '<个人nginx镜像标签>'
```

采用 Certbot 5.4+ 的 IP/shortlived 证书，先验证 staging 再申请公开证书；nginx 只监听 443 并转发内网后端。配置、证书及续期日志均在个人 runtime，不改全局 nginx、防火墙、认证文件或 Docker 配置。访问日志关闭，避免记录私有产物地址。证书约 160 小时有效，独立后台进程每 6 小时检查续期并重载自己的 nginx 容器；续期 dry-run 已验证通过。主机重启后需恢复 API 与该续期进程，不能仅凭 nginx 容器重启就认定整条服务恢复。

```bash
python3 lab/labs/e11e12/https_gateway.py renew --runtime '<原个人HTTPS运行目录>'
python lab/labs/e11e12/verify_https.py --url '<实际HTTPS地址>' \
  --credentials '<私有凭据JSON>' --job-id '<已成功任务>' --out lab/work/https-check-NEW.json
```

## E12 串联

复制 `config.example.json` 到忽略的个人 work 目录，换成真实仓库、旧/新 SHA、预期输出和头文件变更验证参数。项目须满足 A 组支持范围，且提前加入服务 allowlist。

通过私有环境变量提供 `A07_API_TOKEN`、`B07_USER`、`B07_PASSWORD`、`LLM_API_URL`、`LLM_API_KEY`、`LLM_MODEL`，然后在 **A组服务所在的Docker主机** 执行：

```bash
python3 lab/labs/e11e12/orchestrate.py \
  --config lab/work/my-e12.json --out lab/work/e12-pair-NEW \
  --a-url http://127.0.0.1:18087 \
  --draft-url 'https://<B组地址>/b07/draft' \
  --repair-url 'https://<B组地址>/b07/mdfixer'
```

如使用私有 CA，显式传 `--ca-file <CA文件>`；不会跳过 TLS 验证。

串联脚本使用同一 trace_id；各服务保留自己的 job_id。它下载并校验本轮报告，再发送 B07 修复请求。B07 的 SUCCEEDED 不等于补丁已接受，还要求 output.accepted=true 和非空 git_patch。之后在隔离 Git 副本中应用补丁，重新执行 A 组全量检测，要求无 MD；允许 RD 保留。原始目标提交不被修改，派生结果以“原提交＋补丁 SHA256”标识。

### DRAFT 环境如何真正进入检测

B 的 image_ref 是 B 主机上的本地标签，A 不能直接使用。脚本取 DRAFT 返回的 Dockerfile，在 A 主机构建，再派生安装 Python/Git/GCC/Make/strace 的分析镜像，将这个镜像提交给 A API。当前环境桥接支持 Debian/Ubuntu apt 系基础镜像；其他镜像会明确构建失败，不会改用原工具链冒充成功。

## 当前验收边界

A 组真实 API、容器检测、超时清理、报告下载均已验证。B 组固定源码的真实报告消费/补丁生成与 A 组复检也通过。尚未完成：配置 B 组部署的产物读取入口、共享可克隆项目、可用 LLM 配置下的真实 DRAFT，以及通过 B 组部署 API 跑通完整五阶段。不能据本地线路测试宣称 E12 全部验收完成。
