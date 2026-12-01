# 禅道同步规则

用于把本地需求、测试点、测试用例、Bug 或执行结论同步到禅道。

## 写操作门禁

以下动作必须先获得用户确认，并记录到 run state `confirmations[]`：

- 创建、更新、删除、上传测试用例。
- 创建、关闭、重开、更新 Bug。
- 修改需求、任务、状态、评论或附件。
- 批量回填 ID 或批量替换字段。

读取禅道可用于 intake，但读取失败不能当作对象不存在的证据。

## 用例标题前缀

上传到禅道时，测试用例 title 可按模块加前缀，便于筛选。

前缀与模块映射必须来自 Project Profile 的 integration config 或用户确认，
本 Skill 不提供默认产品、模块或前缀。

规则：

- 前缀只加在上传到禅道的 title。
- 本地 Markdown 标题不加模块前缀。
- 上传 title 去掉本地 `TC-001：` 前缀后再加模块前缀。

示例：

```text
本地：TC-001：用户登录页面验证
禅道：【administration】用户登录页面验证
```

## 更新操作（zentao-cli v0.1.7+）

当前环境应使用 **zentao-cli ≥ 0.1.7**（本地验证版为 0.1.8）。`update` 会先 GET 当前对象，再把未显式传入的字段用现值填充后 PUT，避免禅道 PUT 清空未提交字段。

规则：

- 一般对象：只需传**想改**的字段。
- `testcase update`：**仍必须传 `--title`**（即使标题不变）；`steps` / `expects` / `stepType` / `precondition` / `pri` / `type` 等未传字段会自动保留，不必全量重传。
- v0.1.6 及以下没有自动补全；若被迫使用旧版，用例更新必须同时传全量字段，避免空写。不要假设旧 CLI 与本仓库规则一致。
- 更新成功后抽查：`zentao testcase <id> --pick=id,title,pri,type,precondition --format=json`（需要步骤时再查完整详情，避免默认拉全量）。

## 测试用例上传 payload

上传测试用例时必须按当前安装的 `zentao-cli` schema 组织步骤字段。升级 CLI
后先用只读命令和 `--help` 核对字段，再执行写操作。

关键定义：

```js
steps: {
  type: "array",
  items: { type: "string" },
  description: "用例步骤"
},
expects: {
  type: "array",
  items: { type: "string" },
  description: "用例步骤期望"
},
stepType: {
  type: "array",
  items: { type: "string" },
  description: "用例步骤类型(step 步骤 | group 父级步骤)"
},
type: {
  description: "用例类型(unit 单元测试 | interface 接口测试 | feature 功能测试 | install 安装部署 | config 配置相关 | performance 性能测试 | security 安全相关 | other 其他)"
}
```

规则：

- `steps` 不是对象数组，不能传 `[{"desc": "...", "expect": "..."}]`；否则禅道可能保存为 `[object Object]`。
- `steps`、`expects`、`stepType` 必须是三个独立的字符串数组，并按数组索引一一对应。
- 普通步骤的 `stepType` 使用 `"step"`；只有确实需要父级分组步骤时才使用 `"group"`。
- 本地 Markdown 中 `操作步骤` 的第 N 条映射到 `steps[N-1]`，`预期结果` 的第 N 条映射到 `expects[N-1]`。
- 上传前确认步骤数和预期结果数一致；不一致时先修本地用例，不要上传。
- `type` 必须使用禅道 schema 枚举值，不要自造英文值。
- `type` 来自本地 `用例类型`：`功能测试` → `"feature"`，`接口测试` → `"interface"`，`单元测试` → `"unit"`，`安装部署` → `"install"`，`配置相关` → `"config"`，`性能测试` → `"performance"`，`安全相关` → `"security"`，`其他` → `"other"`。
- 枚举里**没有** `data`：本地 `数据测试` 映到 `"other"`（若该用例实际靠接口观测，也可归 `"interface"`）。这类「本地标签不在枚举内」的映射要在回执里主动说明，让用户决定是否改，不要静默取一个近似值当结论。
- 本地 `权限测试` / `安全测试` 都归 `"security"`：权限属于安全范畴；落到 `"other"` 会让这批用例在禅道的「安全相关」筛选里消失，也丢掉它们与功能用例的性质区分。

- `precondition` 里的**直引号 `'` 会被服务端转义成 `&#039;`**，读回就对不上：改用全角 `’` 或把 `a['b']` 改写成 `a.b`。
- 追溯关系（TP/REQ）、断言依据、备注**不进用例字段**：title 只留模块前缀 + 本地标题（去掉 `TC-00x：`），`precondition` 只放前置条件（单行、中文分号分隔），`keywords` 与 `stage` 留空；追溯靠本地 artifact 回填的禅道 ID 维持。
- 上传后逐条读回核对六项：标题前缀、标题无本地编号、前置条件单行且无追溯块、步骤条数一致、每步 desc/expect 非空、pri/type 在枚举内。
- **读回核对走 CLI 的 get（`zentao testcase <数值id> --format=json`），不要用 `GET /api.php/v2/testcases/<id>`**。同一对象的 REST GET 返回的是另一种结构，按 CLI 的字段名解析会得到 `title=None / pri=None / steps=0` 这种全 false 的假阴性，看上去像「上传把字段丢光了」而重传一遍。REST 只用在 CLI 没有的能力上（批量建、PUT 改字段）。
- **多条前置条件合并成单行时，先逐条 `rstrip('。；')` 再用全角分号连接**。直接 join 会产出「…正常登录访问。；目标工位…」这种双标点，自己的单行校验会把它判脏，还得再发一次 PUT 纠正。
- **每个字段上传前先 `.strip()` 并剥掉 markdown 标记**：服务端会 trim 首尾空白，本地期望值末尾多一个空格，读回就逐字不等，看起来像「丢了一个字」（实测一条 `expect` 尾部空格导致 42/43，重发无用，只能本地 trim）。反引号与 `**加粗**` 同样要剥：禅道不渲染 markdown，步骤里写 `` `http://...` `` 用户看到的就是带反引号的串。统一 `s.replace('`','').replace('**','').strip()` 后再上传与比对。

错误示例：

```json
{
  "steps": [
    {"desc": "步骤1", "expect": "结果1"}
  ]
}
```

正确示例：

```json
{
  "productID": 42,
  "title": "库存不足时提交订单应提示缺货商品",
  "precondition": "已登录；购物车中商品库存不足",
  "steps": ["提交购物车订单"],
  "expects": ["页面提示库存不足并标识对应商品"],
  "stepType": ["step"],
  "pri": 1,
  "type": "feature"
}
```

推荐上传命令：

```bash
zentao create testcase --product 42 --data '{"productID":42,"title":"库存不足时提交订单应提示缺货商品","precondition":"已登录；购物车中商品库存不足","steps":["提交购物车订单"],"expects":["页面提示库存不足并标识对应商品"],"stepType":["step"],"pri":1,"type":"feature"}'
```

## 上传前查重（分页扫全，按 id 去重）

产品用例总数常远超单页上限，默认列表看不出全貌：

- 先取 `pager.total`，再 `--recPerPage 500 --page N` 翻页，**按 id 去重**后判定。只看第一页会得出
  「没有重复」的错误结论——目标整批可能整页落在后面几页。
- 超出末页时 CLI 会**重复返回最后一页**而不是空页；终止条件用「本页 id 全部已见过」，不要只看
  条数、也不要等一个空数组（等不到）。
- 已有同前缀用例**不等于**重复：同前缀常是同一功能的**上一轮**用例集（基础视图 vs 本轮增量改造）。
  逐条读标题判断覆盖点是否相同，只有覆盖点不重叠才建新；重叠的走 update 纠正，不要重建。
- 前缀本身沿用既有系列：同产品里已有一批同前缀用例时，那个前缀就是本产品的约定，不要在它旁边
  自造一个近义前缀（会让两批用例在列表里分裂）。

## 测试用例 ID 空间与创建输出（实测坑）

- `testcase create` 的输出是**文本**（`* message: 保存成功` / `* id: <n>` / `* status: success`），**不是 JSON**——不要用 `json.loads` 解析，从文本里取 `* id:` 后的数字；get/list 默认才是 JSON。
- 产品用例**列表**接口返回的 `id` 是另一种表示（形如 `case_15xx`），与 create/get 返回的**数值 id 不属于同一命名空间**；列表的 `--search` 与 `--filter "id>N"` **匹配不到刚创建的用例**。
- 因此：回填与引用一律用 **create/get 返回的数值 id**（`zentao testcase <数值id>` 可查到）；确认新用例确已入库看产品用例 **`pager.total` 增量**（创建前后各取一次），不要靠列表的 search/filter 判定。
- `get` 把 `steps`+`expects` **折叠进 `steps[]`**（每项含 `desc`=步骤、`expect`=期望），`expects` 与 `stepType` 字段返回 `null`——抽查步骤读 `steps[].desc`/`steps[].expect`，不要误以为期望丢了。

## 批量纠正已上传用例（改口径时）

口径写错（标题带了本地编号、`precondition` 多行或被塞进追溯/备注、`keywords`/`stage` 被写得一团）时，用 **update 就地纠正，不要删了重建**：

- `PUT /api.php/v2/testcases/{id}`，body 带上你要控制的全套字段（`module` / `title` / `precondition` / `pri` / `type` / `steps` / `expects` / `stepType` / `keywords` / `stage`），读回即按提交值生效。
- 数值 id 保持不变 ⇒ 本地 artifact 的「外部用例ID」回填不用重做；删重建会换 id 并把回填全部作废。
- 要清掉脏值就显式传**空串**（`"keywords": ""`、`"stage": ""`），不传等于保留旧值。
- 逐条核对不要只查「保存成功」：标题前缀、标题无本地编号、`precondition` 单行且无追溯块、步骤条数、每步 `desc`/`expect` 非空、`pri`/`type` 在枚举内，全部与提交值**逐字相等**才算过；不一致先查转义（直引号 → `&#039;`）。

## 备注回填（只加评论、不改状态）

回归结论、评审意见这类「只加一条话」的需求，在 CLI 侧没有专用命令：`zentao bug help` 的
扩展操作只有 `activate` / `close` / `resolve`，`zentao do bug comment` 直接报「不支持的操作」，
`zentao bug update help` 的字段表里没有 `comment` —— 只有 `close` / `resolve` / `activate`
的 `--help` 才列出 `--comment`。

**只加备注、不改状态**用 update 的 `comment` 字段：

```bash
# 正文含换行/引号时，先用 python 打包成 JSON 文件，避免 shell 引号把内容截断
python - <<'PY'
import json, pathlib
text = pathlib.Path('/tmp/comment.txt').read_text().rstrip()
pathlib.Path('/tmp/comment.json').write_text(json.dumps({'comment': text}, ensure_ascii=False))
PY
zentao bug update 1815 --data "$(cat /tmp/comment.json)"
# → * status: success / * message: 保存成功 / * data: <id>
```

v0.1.7+ 的 `update` 先 GET 现值再用现值填充未传字段，因此只传 `comment` 不会清空标题、
严重度、重现步骤，也不会改状态。**但这条命令成功只证明「有人编辑过」**：`lastEditedDate`
变新、`lastEditedBy` 变成当前账号，都不能证明 `comment` 字段被服务端接受。

### 反查备注是否真的落库

禅道 v1 没有备注/action 的只读端点：`/api.php/v1/bugs/<id>/actions` 与
`/api.php/v1/bugs/<id>/comments` 都是 `404 not found`，`?with=actions` / `?with=comments`
返回 200 但正文里搜不到备注内容。可靠通路是 web 页面：

```bash
# token 在 ~/.config/zentao/zentao.json（profiles 是列表，字段 server / account / token）
# 把 token 当会话 cookie 用，直接取详情页 HTML
curl -s -H "Cookie: zentaosid=<token>" "<server>/bug-view-<id>.html" > /tmp/bug.html
```

判定：在 HTML 里搜备注**首句关键字**，再逐项核对关键段落（分节标题、数据表首行、末尾
路径段）都在 —— 长备注容易被截断或整段丢失，只看首句会漏。核对通过再向用户报「已回填」，
并在本地 execution-record 的「测试管理平台」行写清时间、调用方式、状态未变、反查结论。

### token 与返回结构

- token 存在 `~/.config/zentao/zentao.json`（**不是** `~/.zentao/`），`profiles` 是**列表**，
  每项字段为 `server` / `account` / `token` / `user` / `loginTime`。选定账号要按 `account`
  匹配，不要取 `[0]`。裸调 API 时 header 用 `Token: <token>`。
- **反复探测会把自己探测掉**：连续用错鉴权方式打几次 401 后，token 会失效并开始返回
  `E1004`。重登即可（`ZENTAO_ACCOUNT=<account> zentao login --useEnv`），不要据此
  认定「API 打不通」。
- `zentao bug <id> --format=json` 顶层**就是** bug 对象（没有 `data` 包装）；脚本里
  `d['status']` 抛 KeyError 通常是 token 失效、CLI 回的是错误体 —— 先重登再解析，
  不要以为是返回结构变了。
- 备注正文用**纯文本**：禅道不渲染 markdown。禁止 `**加粗**`、\`反引号\`、`| 表格 |`、`### 标题`、`- 列表`、`> 引用`——这些会原样显示成符号。换行机制为 `<br />`（一个换行一行，不要用空行堆白）；编号用 `1)` `2)` 或 `①②③`；强调用【】或中文书名号；对齐用全角空格少量缩进即可。

**只传 comment 也会改动其它字段**：`zentao bug update <id> --data '{"comment":…}'` 在已解决的 bug 上会把 `resolvedDate` 改成编辑时刻（实测 1816：2026-10-21 17:48:00 → 2026-10-22 09:11:04，action 里留下「修改了解决日期」）。v2 update schema 里**没有** `resolvedDate` 字段，CLI 无法回写；回填备注后必须 `zentao bug <id>` 复核 `status / resolvedDate / resolvedBuild / assignedTo`，不要只核备注。

## 同步纪律

- 上传前检查本地 artifact metadata 和 traceability。
- 已有禅道数字 ID 的用例默认跳过，除非用户要求更新。
- 上传成功后立即回填返回 ID；未回填视为流程未完成。
- 回填必须用唯一上下文，禁止把所有 `未上传` 替换成同一个 ID。
- 上传 / 更新后抽查禅道记录，确认 title、precondition、steps、expects 未丢失或误清空。
- `precondition` 避免真实换行；多条件用中文分号分隔（换行会在 shell 里截断参数，导致禅道前置条件为空）。

## 失败处理

- token 过期或权限错误时，记录环境阻塞，不继续假设同步成功。
- 搜索无结果时，记录 search evidence；不要断言对象不存在。
- 批量写入部分失败时，保留成功 ID、失败原因和重试计划。
