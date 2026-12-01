# 版本源码同步规则

用于 release acceptance 中按版本 tag 锁定本地源码，并基于该源码生成验收计划、pages/cases 或报告。

## 核心规则

- Agent 自己同步本地源码，不要求用户逐仓库手动 pull。
- 版本验收以 tag 语义为准：锁定 `refs/tags/<tag>`，不是同名 branch。
- 如果同名 branch 和 tag 同时存在，仍以 tag 为准。
- 不要在 detached HEAD 上执行 `git pull`。
- 保留未跟踪的 `.zread/`、`docs/` 等知识或说明目录，不要清理。

## 推荐流程

对 Project Profile `repositories.product` 映射出的相关 dev repo 执行：

```bash
git fetch --tags --force --prune origin
git checkout refs/tags/<tag>
git rev-parse --short HEAD
git branch --show-current
git describe --tags --exact-match
git status --porcelain
```

期望结果：

- `git describe --tags --exact-match` 返回目标 tag。
- `git branch --show-current` 为空，表示 detached HEAD。
- 工作区若有未跟踪知识/文档目录，需要记录但不删除。

## 写验收资产前

- 先读当前 pages/cases 或已有验收资产。
- 先读 `templates/` 对应模板。
- 从 tag checkout 的源码读取真实文件和行段。
- 知识库只作业务语义支持，不能作为唯一风险证据。

## 写验收资产后

- 检查源码证据路径不带旧本地根目录前缀。
- 检查证据路径存在，行号未越界。
- 检查 pages/cases 的 ID 引用未悬空。
- 新生成并计划上传的用例默认标记未同步，不保留过期外部 ID。
- 把 repo、tag、commit、文件证据写入 run state。

# 部署态取证（回答「这个版本确定吗 / 是不是最新的镜像」）

源码 tag 锁定的只是「应该是什么」，下面这套取证回答「实际跑的是什么」。两者不一致时以运行态为准。

## 0. 入口与跨机执行

- 内网 GitLab 走 `.env` 的 `GITLAB_BASE_URL`（形如 `http://<ip>:<port>`）。公网域名从开发机走 https 常超时（有时 http 回 200，但拿回的是跳转页而非 API）。
- 查项目：`GET <gl>/api/v4/projects?search=<kw>&simple=true`，header `PRIVATE-TOKEN: $GITLAB_PRIVATE_TOKEN`。服务源码仓常不在望文生义的组下 —— 按组整列一遍（`/groups/<group>/projects?include_subgroups=true&per_page=100`），再用 `repository/tree` 是否含 `Dockerfile` / `run.py` / `app/` 确认。
- registry 认证取目标机 `~/.docker/config.json` 的 `auths["<host>:5000"].auth`（base64），只在命令替换里用、不打印。
- 跨机多步操作先 `scp` 一个小 python/shell 脚本过去跑，不要把多行 curl 塞进 `ssh "…"`（引号嵌套必炸）。

## 1. 运行态：pod 实际镜像

```bash
kubectl -n <ns> get pods -o jsonpath='{range .items[*]}{.metadata.name}{" | "}{.status.containerStatuses[0].imageID}{"\n"}{end}'
kubectl -n <ns> get deploy <name> -o jsonpath='{.spec.template.spec.containers[*].image}'
```

`imageID` 是 config digest（`sha256:…`），`image` 只是声明值。两者矛盾时以 imageID 与容器内容为准。

## 2. registry：最新的 tag 是哪个

tag 列表按字母序返回，位置不代表新旧，必须取 created 时间：

```
GET /v2/<repo>/tags/list?n=1000                                     → tags
GET /v2/<repo>/manifests/<tag>   Accept: oci.index + manifest.list   → 取 platform=amd64 子 digest
GET /v2/<repo>/manifests/<child>                                   → config.digest
GET /v2/<repo>/blobs/<config>                                      → created
```

- 单架构镜像直接是 manifest，`config.digest` 一步到位；多架构 index 用 `HEAD` 取 `Docker-Content-Digest` 不稳定，改用 GET 解析。
- `manifests/<tag>` 回 `{"errors":[{"code":"NOT_FOUND"}]}` = 该 tag 已从 registry 删除（节点可能仍有本地缓存）。
- 同一 repo 常有语义 tag（`latest`、`v*`）与 commit short-id tag 指向同一 config digest，用 config digest 去重。

## 3. 代码级等价性（决定性判据）

从镜像层解出目标文件算 md5，与运行容器内同一路径对照：

```python
for layer in manifest["layers"]:
    blob = fetch(f"/v2/{repo}/blobs/{layer['digest']}")
    raw = gzip.decompress(blob) if blob[:2] == b"\x1f\x8b" else blob
    tf = tarfile.open(fileobj=io.BytesIO(raw))
    for m in tf.getmembers():
        if m.name.lstrip("./").endswith(TARGET):
            md5(tf.extractfile(m).read())      # 后层覆盖前层
```

```bash
kubectl -n <ns> exec <pod> -- sh -c 'find / -maxdepth 4 -name <file> -not -path "*/site-packages/*"'   # 先确认真实路径
kubectl -n <ns> exec <pod> -- md5sum <file>
```

GitLab 侧对照同一路径在不同 ref 的 blob：`GET /projects/<id>/repository/files/<url-encoded-path>?ref=<sha>` → `content`(base64) → md5。

## 4. 判读表

| 现象 | 含义 |
|---|---|
| deploy tag 在 registry NOT_FOUND，pod 仍 Running | 节点本地缓存；按 tag 查版本必然失败，改走镜像层/容器 md5 |
| deploy tag 对应 commit A，容器文件等于 commit B | tag 被重新推送过，deploy 版本标识不可信，单独记一条给运维 |
| 容器内文件 md5 = 两个 commit 的 md5 | 两 commit 内容等价（分支间重复提交 / cherry-pick） |
| 容器内路径不存在 | 先 `find` 定位；不同镜像把代码放 `/app` 或 `/home/src`，不要假设 |
| `grep -c "def <新函数>"` 命中 | 只能证「是新版」，证不了「是哪个 commit」，仍需 md5 对照 |

## 5. 升级前置与验证

- 新版把「运行时自建表」改成「要求表已存在」时，从该版本 DDL（如 `scripts/db/*/01_oee.sql`）提取表名，逐张 `SELECT count() FROM <db>.<table>` 确认存在**且有数据**；缺表会直接抛 `… does not exist … Run <init job>`。
- 字段契约：把新 DDL 的列与 `system.columns` 对照，列数与关键列一致才说明只改了建表位置而非契约。
- 升级后验证：查调度表下一轮 `pipeline_run` 状态（COMPLETED、无 FAILED），比等业务数据更新快。
- 回滚点（旧 tag + deployment 名）以可直接复制的 `kubectl set image` 写进 run state。
