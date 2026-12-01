# ZenTao v1 数据模型与查询语义

读禅道对象**关系**（哪个字段连哪个对象）或做跨对象统计/报告之前读本文。
只讲真实连接键与字段可用性——这些在 `... create help` 里看不到。

## 对象图：谁能连到谁

- **story（需求）**：product、branch、module、plan、category、stage、status、
  openedBy、openedDate、assignedTo、pri、estimate。**没有 finishedDate/closedDate**。
- **task（任务）**：归属 execution（迭代），继承 project/product；有 `story`
  （相关需求，可空）、`parent`/`children`、`fromBug`、type(design/devel/test/…)、
  status(wait/doing/done/closed/cancel)、assignedTo、**finishedBy/finishedDate**、
  closedBy/closedDate、estimate/consumed/left、progress。
- **bug（问题单）**：product、branch、module、**project**、**execution**、
  **story（相关需求）**、**task（相关任务）**、**testtask（测试单，反向）**、**toCases**、
  severity(1-4)（**只有数字**：中文文案「致命/严重/一般/提示」在服务端配置里、**接口不返回**，
  报告要显示文案只能本地映射，且不同实例用词可能不同，如「轻微」）、pri、**type**、status(active/resolved/closed)、**resolution**、
  openedBy/openedDate、assignedTo、resolvedBy/resolvedDate/resolvedBuild、
  closedBy/closedDate、steps。
  - `type` 是禅道**原生**分类，可直接当「代码引入 / 非代码」的口径，**不要自造字段**：
    实测某产品 614 条里 codeerror 478、designdefect 71、requirment 46、performance 11、
    config 3、other 3、modification 2。归类规则由用户定，Skill 不自行推断。
  - `resolution` 有值且可用：fixed / tostory / willnotfix / bydesign / notrepro / duplicate。
- **testcase（用例）**：product、module、**只有 story**——**没有 task/execution 关联**。
  v1 只能在**创建时**用 body 的 `story` 关联需求，没有单独的"关联用例与需求"接口。
- **testtask（测试单）**：productID、name、build(版本)、execution、type、owner、
  status、begin、end、desc（另有 createdBy/createdDate/buildName/executionName/members）。
  它**没有指向 task 的字段**，也没有枚举自身用例的字段；`realFinishedDate` 常为空，
  做时间归属用 `begin` 更稳。
  - **反方向可用**：`bug.testtask` 存在（bug → 测试单），所以「某测试单下的 Bug 数」
    可以从 Bug 侧归集（`bug` 列表 `--pick` 就能取到）。但填充率低——实测某产品
    614 条 Bug 中约 176 条非 0（≈29%）。
  - 少数测试单在 `desc` 里手写 `task-view-N.html` 链接指向 Task（实测 20 个里只有 2 个）
    ——**不可当作可靠关联**，只能做提示。

能用的 join 字段：`bug.task`（bug→task，**人工填**的「相关任务」）与它的**反向**
`task.fromBug`（task→bug，由「转任务 / converttotask」动作写入）；需求侧
`bug.story` / `task.story` / `testcase.story`（↔需求）。把 "Feature" 定义成 task 时，
Bug 用 `bug.task` **或** `task.fromBug` 归集；**它的用例从 task 取不到**（用例只认 story）。

⚠️ **bug↔task 有两条方向，必须都查。** `bug.task` 是人工填的「相关任务」，填充率低；
`task.fromBug` 是「由 Bug 创建任务」时服务端自动写的反向链接，覆盖的是**另一批** Bug
（被转成任务的那些）。两者常常互补、不重叠：实测某产品某季度 144 条 Bug，`bug.task`
只覆盖 12 条（8.3%），`task.fromBug` 另外覆盖 13 条，两者合计 25 条（17.4%），这 13 条正是
`bug.task` 为 0 的。所以**在判定 bug↔task 关联不可用之前，先把 `task.fromBug` 也扫一遍**
（对已拉到的每个执行的 task 列表加 `--pick=...,fromBug`，用已取回的数据建反查表，零额外请求）。
校验某条 fromBug 是否真实，看该 Bug 详情 `actions` 里的 `converttotask` 动作——它的 `extra`
就是被创建的那个 task 链接。反向的 `bug.toTask` **不可靠**（缓存会漏记，实测有 `toTask=0`
而对应 task 的 `fromBug` 确实指向它），取这条关系**只用 `task.fromBug`**。

⚠️ **`bug.task` 的填充率是人工维护的、会随时间变化，不要引用任何存下来的百分比。**
同一产品同一季度，测试侧持续回填「相关任务」后，覆盖率可以从个位数涨到三成以上——完全取决于采集时点。
所以填充率 / 匹配率必须**每次采集当场重算**；文档、历史报告、旧产物里的百分比只是「当时的测量」，
不能当现状引用。要更新已发布的数字就重采 + 重生成，不要手工改（重采会刷新时点字段，见下）。

⚠️ **`task.fromBug` 与 `bug.task` 是一对互补但语义不同的关系，不能并入同一个「关联」口径。**
「转任务」生成的 task 与其源 Bug **1:1 同源**（连任务名都等于缺陷标题）：它测得的是
「这条 Bug 被转成了修复任务」，**不是**「这条 Bug 归属到哪个交付功能」。把两者混进
「每个任务的关联 Bug 数」或「Bug→任务匹配率」，等于同一实体既算任务、又算它自己的关联
缺陷——数字虚增，且功能任务与修复任务的关联数从此不可比。正确用法是**分开**：
`bug.task` 作 Bug 归属（质量信号）；`task.fromBug` 只作**任务分类**（识别「缺陷修复任务」，
在「完成任务数」里单列一类），其源 Bug **不计入**「关联 Bug」。**是否合并成同一口径必须先
跟用户确认，别默认合并**——发现一条新关联就并进指标是常见错误。

⚠️ **字段存在 ≠ 有数据。** `bug.task` / `bug.story` 在很多实例里填充率低——实测某产品
**614 条** Bug 中约 **138 条** task≠0、**14 条** story≠0，落到某一季度的更少。唯一普遍
非空的横向联系是 **`execution`**：task、bug、testtask 都带 execution。所以出跨对象报告前
**先算一遍关联字段的填充率**；填充率低时只能退到「按迭代聚合」或推动测试侧回填，
不要照字段存在就出「每个 Feature 的 Bug 数」——大半会是 0。

⚠️ **算填充率必须用全量。** Bug 列表默认把已关闭的过滤掉（见下「CLI 查询语义」），
拿默认结果算填充率会得出「几乎全空」的错误结论，进而误判整条 join 不可用。

## 时间归属用哪个日期

- task → `finishedDate`（实际完成）/ `closedDate`
- bug → `openedDate` / `resolvedDate` / `closedDate`
- story → 只有 `openedDate`

所以"某季度/时间窗内完成的对象"这类口径，被统计的实体只能是 **task**（或 bug），
不可能是 story。用 story 做时间窗归属前先确认它有完成日期字段——它没有。

## CLI 查询语义（zentao-cli 0.1.x）

- 可执行文件是 **`zentao`**，包名才叫 `zentao-cli`。
- **任务列表只能按执行拉**：`zentao task --executionID=<id>`
  (`GET /executions/{id}/tasks`)。CLI 没有按项目/产品拉任务的上下文参数。
- **任务列表默认只返回未关闭**（query `status` 默认 `unclosed`）。要全量传
  `--status=all`，或 `--params '{"status":"all"}'`。统计历史周期时这一步常被漏掉。
- **每个列表都有自己的默认状态过滤，且静默生效**——不报错，只是少拿数据，所以极难
  察觉。bug 的 `browseType` 默认 `unclosed`，不传 `--browseType=all` 就**漏掉全部已关闭
  Bug**（实测某产品因此从 614 条掉到 12 条，且剩下的全是 active）。做任何全量统计前，
  先对每个用到的列表确认它的默认过滤并用 `all` 覆盖。
- bug / testcase / testtask 列表用 `--product` / `--project` / `--execution`。
- **枚举执行（迭代）不要只依赖 `zentao execution`**：某些 CLI/服务器版本组合会
  退回 v2 遗留端点并报错（v1 `/executions` 不存在）。兜底：对 executionID 区间逐个
  `task --executionID=N` 反查有任务的执行，或把执行清单固定在 config 里。
- **`--format=json` 的列表外壳是 `{"status","data":[...],"pager":{...}}`**——数组在
  **`data`** 键下，不是 `bugs`/`tasks`/`stories`；`pager.total` 可用。`--format=raw`
  才是服务端原始响应（用原名键）。取值时两种键都兼容，别只按对象名找数组。
- **翻页按模块区别对待，别假设一套参数通用**（实测同一服务器、同一 CLI 三者行为不同）：
  - `bug`：认 `--recPerPage`（上限 1000）+ `--page`，能一次拉全（实测 614 条单页返回）。
  - `testcase`：**忽略 `--recPerPage` 标志**，只认 `--params '{"recPerPage":1000}'`；翻页同理用 `--params '{"pageID":2}'`，`--page` 无效。
  - `testtask`：**`--page` / `--recPerPage` / `--all` / `--limit` / `--params` 全部无效**，恒返回最新一页
    （实测 20 条，`pager.page` 恒为 1）。`--sort` / `--filter` 是**客户端**行为，只在已取回的这一页里起作用，
    **露不出更旧的记录**——所以「升序拿一批 + 降序拿一批取并集」救不了它（两页是同一批 id）。
  → 不可翻页模块（如 `testtask`）：**它也没有 get/详情动作**（`zentao testtask <id>` 报 E2005），
  所以「定 id 上界后逐条 get」这条捷径走不通。可行做法是用**执行枚举**：对与任务相同的 execution
  扫描区间逐个 `testtask --execution=<n>`，按目标字段（如 `product`）过滤、按 id 去重，
  最后**用产品级 `pager.total` 校验数量相等**；不等就报错，绝不静默少采。
  用**绝对路径**调 CLI（后台/非交互 shell 的 PATH 常不含 `zentao`）。
- **终止条件以 `pager.total` 为准，不要用「本页返回数 < 请求数」**：服务端会无视你请求的 `recPerPage`
  （实测请求 1000 仍只回 20），后者会把「只给了一页」误判成「已取完」。
- **不要把 `--all` 和 `--pick` 一起用**：组合后返回空数组。要选择就用
  `--pick`，要全量就用 `--all`。
- **详情走 `--id=<id>`**：`zentao project <id>` 这种位置参数会报 E2005，写
  `zentao project --id=<id>`。注意不对称：**product 允许位置参数**（`zentao product <id>` 直接给详情），
  project 不行。
- **`get <module> <id>` 不是通用形式**：`zentao get project 60` 报 **E2005**（该模块没有 get 动作）。
- **`--filter` 不要用来按 id 取单条**：`zentao project --filter=id=60` 会被**忽略**、照旧返回全量列表。
  按 id 取单条要么用 `--id=<id>`（仅限有详情动作的模块），要么拉列表后在客户端按 id 匹配。
- **取对象名称（如报告里显示「名称（ID）」）**：产品名用 `zentao product <id> --format=json`——
  单对象详情的外壳是 `{"status":"success","data":{...}}`，**`data` 是 dict 不是数组**，按列表找
  数组的解析器会报错，必须单独解析；项目名没有可用的详情动作，用 `zentao project --pick=id,name`
  拉全量后按 id 匹配。实测 product 11 = `智能制造-ePVS`、project 60 = `ePVS`。名称取不到时降级留空即可。
- **免密重登**：环境里已给 `ZENTAO_URL` / `ZENTAO_PASSWORD` 时，补一个账号名
  （`zentao profile` 里可见）再 `ZENTAO_ACCOUNT=<account> zentao login --useEnv
  --silent` 即可；缺 `ZENTAO_ACCOUNT` 会报 E1001。密码由环境提供，**不要读 CLI
  凭证文件、不要把 token 打进日志**。
- `--pick=<fields>` 裁剪字段；`--format=raw` 原样吐 API 响应——**用它发现
  create/update schema 没有公开的响应字段**。
- **`--format=json` 下错误体也是 JSON**：`{"error":{"code":"2008","message":"…"}}`，
  且退出码为 1；文本形式 `Error(E2008): …` 只在 markdown/raw 输出出现。写脚本时
  **先 `json.loads` stdout 识别 error 对象，再判 returncode**——顺序反了会把可识别的业务
  错误当成未知崩溃抛出，既报不对码也跳不过去。
- **批量扫描要按错误码跳过**：无权访问的迭代返回 E2008（"您无权访问该迭代！"），
  另有 E2002 对象不存在 / E2005 操作不支持 / E2006 无权限。扫 ID 区间时对
  2002/2005/2006/2008 跳过继续，别让一条失败中断整轮。
- **逐条 `get` 的响应错误必须显式抛出，不能吞成空值**：把 `E1004`（token 失效）/ `E2006` 当成「对象不存在」，
  整轮会表现为「数量不足」而不是「登录失效」（实测：token 中途失效时逐条 get 全返回空，
  最终报的是「20/29 不完整」，把排查方向带到分页上去）。解析单对象响应时先判 `error` 对象再取 `data`。
- 错误码：`E1004` token 失效（先走上文「免密重登」）。**token 寿命由服务端决定**：v1 token 绑在
  PHP 会话上，存活时间就是 `session.gc_maxlifetime`（默认 1440 秒＝24 分钟；CLI 缓存的
  `serverConfig.expiredTime` 正是这个值），CLI 自己不续期、也没有开关能延长。因此：长采集
  **开始前先登录**，并在每个调用路径上实现「识别 `1004` → 自动重登 → 重试一次」，
  而不是把整轮判死；自动重登要求环境里有账号（`ZENTAO_ACCOUNT` 或 `ZENTAO_USERNAME`），
  没有就无从自动重登。想让**存盘登录长期有效**，只能靠定期活动/重登保活，或由运维放宽服务端
  `session.gc_maxlifetime`。
  `E1001` 缺账号/密码/地址、`E2001` 未知模块、`E2003` 缺必填参数、
  `E3001` `--pick` 字段不存在。

## 绕过 CLI 直接读 v1 端点：actions / 附件 / 对象名称

CLI 的详情动作（`zentao bug <id>` 与 v2 `get`）返回的是**扁平字段**，**不含 `actions`、
`moduleTitle`、`productName`**。要拿这些必须直连 v1 REST 端点：

- 认证：读当前 profile 的 token，用请求头 `Token: <tok>` 直调。**token 在
  `~/.config/zentao/zentao.json` 的 `profiles[]`** 下（字段 `server` / `account` / `token`）；
  注意目录是 `~/.config/zentao/`，**不是** `~/.zentao/`。用 `curl` 直接调（实测可用）。
- `GET <server>/api.php/v1/bugs/<id>` → **扁平对象**，键里含 `actions[]`、`moduleTitle`、
  `productName`；`resolvedBy`/`openedBy`/`assignedTo` 是对象 `{id,account,realname}`
  （v2 与 CLI 只给 account 字符串）。`actions[]` 每项有 `action`（opened/assigned/edited/
  resolved/closed/…）、`actor`、`date`、`comment`、`history[]`（字段级新旧值）。
- **`resolved` 动作的 `comment` 常一句话写明修复点**（改了哪个接口/文件）；Bug 未挂
  MR/commit（`repo=0, mr=0`、`linkMRTitles` 空）时，这是最快的修复来源入口。
- 对照：`api.php/v2/bugs/<id>` 返回 `{"status":"success","bug":{...}}`，**不含 actions**；
  `api.php/v1/bugs/<id>/actions` 返回 404。
- **附件下载用 v1 `api.php/v1/files/<fileID>`**（返回真实字节）。`steps` 里嵌的
  `/api.php/v2/?m=file&f=read&t=jpg&fileID=<n>` 形态**取不到内容**（200、size 0），别照搬。

## 会浪费时间的坑

- **create/update schema 里没有的字段，GET 响应里可能有。** `bug.task` 既不在
  `zentao bug create` 也不在 `zentao bug update` 的字段表里（两者都没有 `task`），
  却出现在 Bug 详情响应中。推论：**用 CLI 无法回写 `bug.task`**——想让 Bug 带上相关
  任务只能靠网页端操作，或改用反向的 `task.fromBug` 读取。判断响应字段要用
  `--format=raw` 打一次 `get`，**不要从 `... create help` 反推**。
- **列表响应可能省略详情响应里有的字段。** 靠某字段 join 之前先探列表形状；
  列表没有就退化为按 id 逐条 `get`（代价是每条一次调用）。把实际走的路径记进
  产物元数据，便于事后核查。
- **`task.assignedTo` 关闭后变成字符串 `"closed"`。** 统计「研发负责人」要取
  `finishedBy`，别用 `assignedTo`——已关闭的历史任务上它多半就是 `closed`。
- **join 字段有值 ≠ 有你想要的粒度。** 关联普遍落在 `execution` 上时，报告只能
  聚合到「按迭代」，出不了「每个 Feature 的 Bug 数」；先跟用户确认口径再采集。
- **用例执行结果（执行次数 / 通过 / 失败 / 阻塞）取不到**：CLI 的模块里只有
  testcase 与 testtask，**没有 testrun/testresult 之类的执行记录端点**，testtask 也不带
  用例计数。用户提这类指标时直接说明不可得；能给的只有产品级用例总数。
- **testcase 列表的 `id` 是 `case_<n>`，与 create/get 的数字 id 不是一套。** 产品用例列表
  （`zentao testcase --product <id> --pick=id,title`）返回的 id 形如 `case_1598`；而
  `zentao testcase <n>`（详情）与 create 返回的是纯数字 id，两者序号也不同。刚创建的用例
  用列表的 `--search` / `--filter "id><n>"` 往往**搜不到**（列表 id 属另一套序列，`--filter`
  按 id 本就不可靠）。→ **上传后回填/校验外部用例 ID，只以 create/get 返回的数字 id 为准**；
  不要用列表去证明「创建成功还是失败」，用 `zentao testcase <n>` 逐条 get 校验，产品级
  `pager.total` 的增量（如 905→916）只作旁证。
- **「Feature」可能是父任务。** task 自带 `parent`/`children`/`isParent`——实测某项目
  479 条 task 中 113 条有 parent、54 个父任务带子任务。若「Feature」指父任务，则
  Feature → Task 走 `task.parent` 可得；若「Feature」就是 task 本身，就没有两层关系。
  **先问清是哪一种再定维度。**
  另：**父任务与子任务的 `type` 可以不同**（实测父任务 study、子任务 devel/test），且子任务
  折叠进父任务、不独立计数——所以按「父任务 `type=devel`」收窄统计单位，会把 devel 子任务
  连同非 devel 父任务**一起丢掉**。要按类型收窄时，先看清层级两端各自的 type，并把该口径
  与「排除了几个」告诉用户。

- **状态是「查询时点」值，禅道不保留历史快照。** 补元数据或重算时**不要重采已发布的周期数据**——
  重采会刷新 bug/task 的 status 等时点字段，昨日发布的数字会变；只回填缺失的元数据字段，其余保持不动。

## CLI 版本：升级前先看它要求多新的服务端

- **CLI 会强制检查服务端版本，不满足就拒绝所有操作**（不是降级、是全部命令报错）。
  实测 0.3.x 起要求禅道 ≥ 22.0，对更低的服务端直接回
  `操作 x/x 不支持当前禅道版本 <ver>，最低版本要求：…`。
  → **不要为了追一个新功能而升级 CLI**；先确认目标版本的版本下限高于你的服务端。
  反过来，某个功能“新版本才有”不代表你能用——老服务端上根本跑不起来。
- 版本间的 schema 交付方式不同：0.1.x / 0.2.x 把模块与字段定义打包在
  `…/zentao-cli/dist/index.js` 里，**可以直接 grep 出来**（比翻文档快）确认某动作/字段
  是否存在；0.3.x 改为运行时获取。
- 想用新版功能又不动服务端时，把候选版本装到临时目录试跑（`npm install
  zentao-cli@<ver> --no-save --prefix <tmp>`），并用 `ZENTAO_CONFIG_FILE=<tmp 文件>`
  指到临时登录态，**不要碰用户现有的登录缓存**。

## “界面上有”≠“接口里有”

产品页面能看到的关系，不一定有可用的接口端点。实测：测试单页面
`/testtask-cases-<id>.html` 能列出该测试单包含的用例，但：

- CLI 的 testtask 模块只有 list/create/update/delete，**没有 cases 动作，也没有 get**；
- 用例侧没有 `testtask` 字段，`testtask <id>` 详情接口不可用；
- 用例的 `execution` 全为 0，无法用迭代间接关联。

→ 承诺任何指标前，先确认存在**可调用的端点**，而不只是存在一张页面。
页面独占时如实说明不可得，并给出最接近的可用聚合（如用例只能按
产品 / 需求 / 类型 / 阶段统计），不要硬造一个近似值冒充原口径。

## 自检报告产物

- **长验证要后台跑，只回报结论。** 单次 `zentao` 调用有 node 启动开销（实测 ~0.7–1 s/次），
  几百次调用串行跑必然超时。把探针写成**后台任务 + 过程写日志文件**，只向用户回报成功/失败与结论
  （本用户明确要求“不要打印日志，只告诉我成功还是失败”）。探针要**跨过时间阈值**才有结论
  （验证 token 寿命就得跑过 24 分钟），短窗口的“都正常”不算证据。
- **生成了图就要实际看**：把 SVG 光栅化成 PNG 再核对，不要只看生成代码就宣布完成
  （macOS：`qlmanage -t -s 1000 -o <dir> <file>.svg`）。核对标题 / 图例 / 数值标签 /
  坐标轴 / 中文。0 值也必须标出，否则“确为 0”与“数据缺失”分不清。
- **手写 SVG 的图例要按文本宽度留间距**：中文全角约等于字号宽（12px 字号≈12px/字），ASCII≈0.58 倍。
  用 `8 * len(name)` 之类等宽估算排图例，中文标签会**重叠**（“完成任务数”“新增 Bug 数”挤在一起）。
  图例/标签定位统一走一个按字符宽度估算的 helper，别在多处各写一遍 `len()`。
