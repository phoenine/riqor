# 入口来源与连通性

用于把飞书文档、禅道 task/story/bug、GitLab MR、本地说明转换为
`agent-next` workflow 的 intake 输入。

## 来源优先级

| 来源 | 应读取内容 |
|---|---|
| 飞书 PRD | 文档正文、标题、章节、验收标准、未决问题 |
| 禅道 task | 关联 story、描述、评论/action、MR 链接、负责人、状态 |
| 禅道 story | `spec`、`verify`、关联 task、fromBug、模块、版本 |
| 禅道 bug | 标题、复现步骤、期望/实际、评论/action、解决版本、关联 story/task |
| GitLab MR | 描述、diff、commit、关联禅道 ID、pipeline 状态 |
| 本地说明 | 用户给出的 Markdown、截图说明、口头范围 |

## Agent-next 规则

- 先记录 `project_id` 和适用 `tracks`，再选择项目映射。
- 用 Project Profile 从远端项目或仓库路径解析本地 product repository。
- 优先读取 Profile 声明的本地仓库；只有本地镜像缺失、过期或需要 MR 元数据时才调用远端平台。
- 读取知识库后，只把真正支撑结论的文件写入 `knowledge_used`。
- 若 track、项目、模块或代码仓库无法确定，记录 open question，不要猜。

### 本地 dev 仓库缺失时从源码平台拉取

Project Profile 只声明仓库路径，不保证本地已 `clone`。发现某个 dev 仓库目录缺失或未拉取时，
用源码平台 CLI 直接拉取（GitLab：`glab repo clone <namespace>/<repo>`；GitHub：`gh repo clone`），
不要因为本地没有就跳过该仓库，或用远端网页猜内容：

- 先确认 CLI 已认证到目标 host（`glab auth status` / `gh auth status`），身份为预期账号再操作；
  本地 HTTP GitLab 需先把 `git_protocol`/`api_protocol` 设为 `http`（否则报
  `server gave HTTP response to HTTPS client`）。
- 目标路径按 Project Profile 的仓库映射落到本地仓目录（如 `outputs/<project>/repositories/<kind>/<repo>`）。
- 拉取（`clone` / `fetch`）是只读获取；把内容复制进共享目录前按确认边界处理。
- 拉取后把 `branch` / `commit` 记入 Run State 的 `repositories[]`，验收以分支 head 为基准。
- **验收基准以远端分支 head 为准，本地检出分支无关**：工作树常停在
  master/develop，而验收需要的是特征分支——一律 `git fetch origin` 后按
  `origin/<feature-branch>` 实读，不要 checkout（Profile 仓的分支切换是
  确认门控的变更），也不要用本地检出的旧 commit 作证据。

### 功能分支还没在本地时怎么定位实现提交

本地 clone 常停在几个月前的 `develop`，功能提交落在开发者自己的分支（`dev_<initials>`、`feat/<关键词>`）。
按这个顺序找，不要凭需求标题猜仓库：

1. 先看本地已有 refs 的时间线：
   `git for-each-ref --sort=-committerdate --format='%(committerdate:short)|%(refname:short)|%(subject)' refs/remotes/origin | head -20`
   —— 最近有提交的分支往往就是目标。
2. 本地 refs 里没有时查远端：GitLab `GET /projects/<id>/repository/branches?per_page=100`，按
   `commit.committed_date` 排序取前 10；或全局搜 MR
   `GET /merge_requests?scope=all&search=<关键词>&updated_after=<日期>`。
3. commit 标题几乎就是禅道任务描述（`feat(installation): seed message types from template on create`
   对应任务「新建 installation 预设消息/状态类型」），用关键词匹配，不要用任务号。
4. 命中后 `git fetch origin <branch>`（只读获取，不是分支切换），再 `git show FETCH_HEAD:<path>` 取内容
   与行号；单文件也可 `GET /projects/<id>/repository/files/<urlencode(path)>/raw?ref=<branch>`。
5. 用禅道 task 的「完成人 + 完成时间」校验：目标分支最后一条提交的作者与日期应对得上；对不上说明还没
   推上来，记成缺通路，不要拿 develop 的代码充当实现证据。

### 不知道哪个仓实现了需求时，按关键词搜全组 MR

`GET /projects/<id>/merge_requests?scope=all&search=<关键词>` 要求先知道是哪个项目，而一条需求常同时
落前端、后端统计、数据管道三个仓，逐个猜仓必然漏。先做一次组级搜索，把候选 MR 全列出来：

```
GET /groups/<group>/merge_requests?scope=all&state=all&search=<关键词>&per_page=50&order_by=updated_at
```

返回项的 `references.full`（形如 `group/sub/repo!12`）同时给出「哪个仓的哪个 MR」。关键词用需求标题里的
产品词／功能名（功能名在 MR 标题与 commit title 里几乎逐字出现），不要用单号。

拿到 MR 后按需取三样：

- 元信息 `GET /projects/<id>/merge_requests/<iid>`：`source_branch` / `target_branch` / `sha` /
  `merge_commit_sha` / `merged_at` / `description`。描述可能是空的，不能据此认为没有范围说明——
  范围往往写在同一批 commit title 里。
- 文件清单与 diff 用 `.../merge_requests/<iid>/changes`；`/diffs` 在改动大或含二进制时可能回 500，
  `/changes` 同构（`changes[]` 的 `new_path` / `new_file`）通常能出。
- 单文件全文 `GET /projects/<id>/repository/files/<urlencode(path)>/raw?ref=<branch>`，ref 直接写分支名，
  不必 checkout。

同一需求还常有一条 Draft MR 落在管道仓：验收范围要单独列一条并注明「Draft、未合入主干」，否则执行阶段
会把「功能没生效」直接记成缺陷。

### 证明验收环境跑的就是这条分支（镜像 tag ≠ 能 fetch 的 commit）

部署清单里的镜像 tag 常是短 sha，但它可能是分支 rebase 后的提交：`git cat-file -t <tag>` 报
`not a valid object name`、`git fetch origin <sha>` 报 `couldn't find remote ref`、
`git branch -r --contains <sha>` 也解析不了。这**不是**「这刀没进任何分支」，而是该对象只在服务端、
本地没有任何 ref 指向它。改走 API 三步：

1. `GET /projects/<id>/repository/commits/<sha>` —— 取标题、作者、时间；标题与 MR head 一致即同一批改动。
2. `GET /projects/<id>/repository/compare?from=<MR head sha>&to=<deployed sha>` —— 返回的 `commits[]`
   主题集合与 `diffs[]` 文件清单都和 MR 对得上，就证明「环境部署的是本分支的 rebase 版本」，可作为
   「已具备验收条件」的证据；若 diffs 为空或含无关文件，说明部署物领先／落后，基线要另定。
3. 结论写成「镜像 tag / 解析出的 commit / 所属分支」三件套进实现证据表与 Run State 的 `repositories[]`，
   只写 tag 的话下一个会话无法判断它对应哪条分支。

## 连通性检查

进入依赖外部系统的 phase 前，按实际来源检查环境组：

- 文档、测试管理和源码平台所需环境组由 Project Profile 或选中的
  integration Skill 声明。

连通性失败时不要继续生成下游测试资产；先记录阻塞原因。

### 可读性 ≠ 已声明

环境组「已声明」不代表来源「可读」。启动依赖外部文档的 intake 前先确认读取路径：

- 门户文档（飞书 wiki / Confluence / 内网 wiki）常有扫码或 SSO 登录墙，agent 无法自助登录。
- **外发通知频道不是文档读取凭证**：例如 `*_HOME_CHANNEL` 之类只是消息出口/群 id，与读取文档的
  App 凭证无关；不要因它存在就以为「该平台已配置」。
- 判定凭证要看值不看键名：键存在但值为空等同未配置。用 `agent-next env --group <GROUP>`
  看 `configured=n/m`，并确认没有可用的 MCP/CLI 读取工具（`hermes mcp list`）。
- 来源不可读时，停下并向用户索取内容（直接粘贴 / 导出为文件给路径），或提出接读取路径的方案；
  不要凭标题、既有产物或猜测继续 intake。

### 平台文档优先用 CLI 读取（不要先上浏览器）

外部平台的官方 CLI 常用 **app/bot 身份**，往往**无需用户 SSO 登录**即可读文档。先试 CLI，
不要把浏览器扫码当默认路径。

- **飞书 / Lark → `lark-cli`**（本机全局安装，配置在 `~/.lark-cli/config.json`，与 `LARK_*`
  环境变量无关；`LARK_*` 为空不影响它）。bot 身份即可读文档：
  - 正文：`LARK_CLI_NO_PROXY=1 lark-cli docs +fetch --doc=<wiki 或 docx URL/token>`，返回
    `data.document.content`（结构化正文）与标题；长文档用 `--limit/--offset`，可用 `--jq` 过滤。
  - 图片与文档内嵌附件（xlsx/csv 等）：`lark-cli api GET /open-apis/drive/v1/medias/<token>/download --as bot`
    （在目标目录内执行；图片落 `image.png`，附件按原名落盘）。**内嵌文件一律走 medias**：换成
    `/open-apis/drive/v1/files/<token>/download` 对 bot 直接 403 —— 403 是选错端点，不是缺权限，
    别急着向用户要授权。
  - 正文里的每张图带自己的 `file_token`，用 shortcut 逐张落盘更省事：
    `docs +media-download --token <file_token> --output ./<名字>.png`。**`--output` 只收当前目录下的相对路径**，
    传绝对路径直接报 `unsafe output path: refusing to …` —— 先 `cd` 进目标目录、用 `./` 开头；同一批多张图
    各给一个显式文件名，别依赖自动命名（默认名会撞）。动 `docs` 的任何 flag 之前先
    `lark-cli skills read lark-doc`：CLI 明令要求，跳过基本等于写出错的参数。
  - 长文档的权威口径（公式、算法、口径取舍）常整块在
    `<synced_reference src-token="…" src-block-id="…">` 指向的**另一篇文档**里，正文只剩一句「见同步块」。
    用 `docs +fetch --doc=<src-token>` 把源文档整篇取下来抽文本；画板用
    `docs +media-download --type whiteboard --token <whiteboard_id>` 导缩略图。缺这一步，需求里的
    「某算法按 X 算」就没有可对撞的条文，D/Q 项会写空。
  - 节点元信息/子页：`lark-cli wiki +node-get --node-token=<完整 wiki URL>`、
    `lark-cli wiki +node-list --space-id=... [--parent-node-token=...]`。传**裸 token** 会报
    `--obj-type is required`，把完整 URL 交给 `--node-token` 让它自己推断类型；返回里
    `has_child: false` 即该页无子页、正文就是全文，不必再翻子页（顺手把 `obj_edit_time` 记成
    PRD 更新日期）。
  - **不要自己拼 `auth/v3/tenant_access_token/internal`**：`.env` 里 `LARK_APP_ID`/`LARK_APP_SECRET`/
    `LARK_TENANT_ACCESS_TOKEN` 通常是键在值空，自建请求只会拿到 `10003 invalid param` 然后误判
    「飞书没配」。凭证在 `~/.lark-cli/config.json`，身份用 `lark-cli auth status` 判。
  - 先跑 `lark-cli auth status` 确认 `bot: ready`；用 `--help` 看 read/write/high-risk-write 风险等级。
- 其它平台同理：先找官方 CLI/API 的 app/bot 读取方式，再考虑浏览器。
- **不要为读门户文档去驱动无头浏览器扫码登录**：一次性配置 + 二维码轮换 + 空闲回收会让扫码几乎必败。
- 平台 CLI 不可用时，才回到上面的「停下并向用户索取内容」。

### PRD 附件与实现仓资源做字节比对

模板驱动的需求（“新建 X 时按模板预设一批数据”）把验收口径全压在一份附件里，所以读到附件后先验真：

1. 下载 PRD 内嵌模板（飞书用 `medias` 端点，见上），算 sha256；
2. 取实现仓里的类路径资源（`src/main/resources/config/templates/*.xlsx` 之类），用
   `GET /projects/<id>/repository/files/<urlencode(path)>/raw?ref=<branch>` 或 `git show <rev>:<path>`
   拿字节，再算 sha256；
3. 相等即可在需求规格的“来源与证据”里写“模板逐字采用 PRD 附件”，并给出 sha256 与字节数——
   这比“内容一致”硬得多；再读两份 workbook 逐行逐单元格对比一次，确认差异行数为 0。

同一份 xlsx 还要按业务口径统计一遍，这些数字直接进需求规格的“关键计算口径”表与 D 项：
每个页签的有效数据行数（合计必须等于需求声称的条数）、空单元格分布、以及不合法取值
（颜色只认 6 位十六进制、布尔只认 `1/1.0/true/0/0.0/false`、优先级带不带 `.0`）。
不合法取值往往是模板自带的脏数据：写 D 项时要写明“事实成立但属模板数据，不是注入逻辑缺陷”，
否则执行阶段看到显示异常会误判为功能未实现。

### 复用既有产物前先核对归属

同名或近名的 scope 目录（`outputs/<project>/features/<月>/<feature>/`）可能属于**另一个需求**
（不同 task/story）。按 task/story 与需求文档核对确认是同一需求，再复用既有产物。

### 多任务合并验收的整合模式

用户可能把多个同链路 task（如采集→处理→导出三层）合并为一条端到端验收，并要求把旧
scope 目录整合进新目录。操作顺序：先逐个拉取 task 详情确认同属一个 execution/版本且边界
咬合（上游产出=下游输入），向用户要新目录名（scope 目录名取该需求的 kebab-case 业务名：一需求一 scope，不带类型、issue 号或版本后缀）；
建新 run 从 Intake 重走，把旧目录的 REQ/风险吸收为新 scope 的来源证据而非整体迁移——
旧 scope 与旧 run 按「先留着待用例阶段一并处置」处理，不要当场删。旧 spec 里越界写入的
邻层内容（如网关 spec 写入了导出层行为）在新 scope 中重新归位到正确的层。

## 需求归档要点

- 原始业务目标和用户可见行为。
- 禅道 ID、飞书文档、MR、commit 的来源引用。
- 受影响模块、接口、页面、数据表或配置。
- 源码阅读范围和结论。
- 待确认问题。
- 是否需要知识库补充；需要时只提 proposal，等待确认。
