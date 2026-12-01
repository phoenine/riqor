# 执行证据包（Execution Evidence）

把 YAML API 自动化接成可消费的证据链：每条结果能追到稳定身份、依据与原始证据。
需要回答「这条通过值不值得信」「失败是产品问题还是用例/环境问题」时读本文件。

## 身份：`AUTO-###`

- 格式是硬契约：`AUTO-\d+`（下游用 `AUTO-(\d+)` 正则从 classname/name 里提取）。
- 映射文件放仓库 `config/`，**不要放 `testcases/`** —— 用例加载器会 `rglob` 整个目录，
  配置文件里的 `version: 1` 这类标量会直接报「不是字典结构」并中止收集。
- 分段让 ID 自解释：YAML 用例 `100–899`，Python 用例 `900–999`。
- 分配后不重排、不复用；新增用例一律追加末尾。按「文件排序 + 序号」派生看似省事，
  但插一条用例就会让后面全体漂移，重跑对不上账。
- YAML 的 case key 不能用 `description` 代替：`description` 可被显式覆盖，key 才是稳定标识。
  在用例模型里单独保留 `case_key` 字段。

## 目录结构

```text
outputs/runs/<execution-id>/
  manifest.json         命令、退出码、代码版本、环境、文件摘要、一致性结论、脱敏规则版本
  case-inventory.yaml   本次选中用例 + AUTO 身份 + source 追溯
  junit.xml             执行状态
  execution.json        逐实例 status/message/duration
  evidence/             脱敏后的请求/响应（结构与掩码规则版本进 manifest）
```

- `code_version` 必须含**工作区补丁摘要**（`git diff HEAD` 的 sha256）。只记 commit 复现不了
  带未提交修改的执行——测试仓库长期处于 dirty 状态。
- `case-inventory.yaml` 的 `cases[]` 形状：`id` + `title` + `source`。`source` 是 dict，
  下游按 `test_cases` / `test_points` / `requirements` / `business_rules` / `risks` /
  `questions` / `data_rows` 取追溯列；缺这些键会显示 `none`，不报错但等于没有追溯。
- **`cases[].id` 必须一条 AUTO 一行。** 参数化产生多个实例时折叠进该行的 `instances[]`，
  不要每个实例写一行 —— 下游按 `id` 建字典，重复 id 直接抛
  `duplicate case definition AUTO-001`，整包读不进来。JUnit 侧相反，保持每实例一条
  `testcase`（`AUTO-001[case-a]`），下游用 `AUTO-\d+` 正则归组，两条路径天然对齐。
- `not_run` **不要**写成 testcase 节点。JUnit 用「缺失即未运行」表达该语义，写进去会让
  两侧实例数对不上。
- 附件 ID（`req-001` / `qry-001`）在每条用例内从 1 开始，所以必须落在
  `attachments/<AUTO-ID>/[<实例ID>/]<kind>/`。共用一个目录会让后一条用例覆盖前一条：附件
  总数看着对，内容全是最后一条的。
- **参数化用例必须再插一层实例目录。** 计数器按实例重置，`a` / `b` 两个参数都会写
  `qry-001`，不隔离就只有最后一组活下来——而报告里的链接正指向它。实例身份的取法见
  「pytest 插件侧容易踩的点」第 8 条。

## 同源与一致性校验

`junit.xml` 与 `execution.json` 必须由**同一份 pytest report 事件**生成，收尾时交叉校验
实例集合、数量、状态；不一致直接抛错，绝不允许静默取其一。两份各说各话的结果比没有更糟。

### 自洽 ≠ 可被消费

只校验「我生成的三件互相一致」远远不够：三方可以完美自洽，下游仍然读不进来
（追溯字段放错层、AUTO 重复、状态词表不同）。

**契约测试必须 import 真实消费方**（`skills/test-execution/scripts/normalize_junit.py` 的
`load_cases` / `load_junit` / `normalize`），拿真实生成的包跑一遍，至少覆盖：

> 同一 AUTO 两个参数实例 ＋ 一个跳过/未运行 ＋ TC/TP 追溯，导入后身份、状态、追溯都保留。

消费方不在时用 `pytest.mark.skipif` 跳过。**不要写一个「模拟消费方」**：照生产端输出形状
写的 mock 会把同一个错误在两边各写一遍，测试照样全绿——那只是把自洽检查又写了一遍。

## pytest 插件侧容易踩的点

1. **内置 `junitxml` 插件无法从 conftest 后置接管。** 它在自己的 `pytest_configure` 里读
   `config.option.xmlpath` 并注册 `LogXML`；conftest 的 `pytest_configure` 已经晚一步，
   加 `@pytest.hookimpl(tryfirst=True)` 也抢不过内置插件。
   → 放弃接管，改用同一份 report 事件自己写 junit.xml，反而天然同源。
2. **改 `item.name` 不会更新 `item.nodeid`。** `parametrize` 的 id 会进 nodeid，但
   `pytest_collection_modifyitems` 里给用例注入的 AUTO 只改了 name。
   → 在收集期建立 `nodeid → auto_id` 表，`pytest_runtest_logreport` 只查表，别回头解析 nodeid。
3. **不能用 `report.when` 当状态键。** `when` 取值是 `setup` / `call` / `teardown`，拿它查
   状态映射表会全部落到默认值 —— 表现为所有失败都被记成 `infrastructure_error`。
   → `when == "call"` 且 failed 才是产品失败；setup/teardown 失败才是基础设施错误。
4. **提取 AUTO 用正则，不要按空格切 token。** `AUTO-900::test_xxx` 这种注入形式切不开，
   会漏掉整批 Python 用例。
5. **`StashKey` 在 pytest 9.x 位于 `_pytest.stash`，不是 `_pytest.config`。** 按旧文档从
   `_pytest.config` 导入会 ImportError，插件整体加载失败（症状是所有用例都报 plugin 错误，
   而不是某条断言失败）。fixture 与 `sessionfinish` 之间传值用 `config.stash[KEY]`，
   **不要往 `config` 上挂自定义属性** —— 不保证生效，读取端拿到 None 就静默跳过收尾。
6. **autouse fixture 不能无差别解析项目配置。** 若它直接依赖「加载配置文件」的 fixture，
   那么任何装了这个插件的仓库里，普通 pytest 测试都会因找不到配置而整体报错。
   → 先看用例有没有元数据（如 `@case`），没有就 `yield` 立即退出；
   配置改成 `request.getfixturevalue(...)` 按需取。
7. **测试异常不会 throw 进 generator fixture —— 失败状态必须在 makereport 里落。**
   pytest 捕获用例异常后是**正常关闭** `yield` 生成器，不会把异常送进去。所以
   `with case_context(...) as ctx:` 里那个 `except BaseException: ctx.mark(FAILED)` 在
   pytest 下**永远不执行**，失败的用例留在 `execution_status=passed`。
   → 在 `pytest_runtest_makereport` 的 `when == "call" and report.failed` 分支里落
   `failed`，异常类型（`call.excinfo.type.__name__`）也在这里取。
   症状极具欺骗性：pytest 退出码是对的（1），只有证据里的状态是假的；
   而手工构造 `ExecutionRecord` 的单元测试全绿，因为它绕过了这条路径。
   推论的通用形态：**记录类字段必须至少有一条端到端测试**（真实启动 pytest 子进程），
   否则测的是「我手工传进去的值」，不是「插件实际会写的值」。
8. **不读 `callspec` 就没有参数实例身份。** `@pytest.mark.parametrize` 的多个实例共用同一个
   `auto_id`，附件计数器又按实例重置，于是都写 `qry-001`，不隔离就只剩最后一组证据。
   → `getattr(request.node, "callspec", None)`，取 `.id` 作实例名、`.params` 作参数摘要；
   非参数化用例 `callspec` 为 `None`，保持平铺路径，不要硬套一层目录。

## 下游消费

```bash
<py> skills/test-execution/scripts/normalize_junit.py \
  --junit <包>/junit.xml --cases <包>/case-inventory.yaml \
  --output <record>.md --entry <feature-quality|bug-regression|release-acceptance> \
  --project-id … --environment … --repository … --revision … \
  --command … --exit-code … --started-at … --ended-at …
```

状态映射：`<error>`→`infrastructure_error`；`<failure>`→`failed`；`<skipped>` 且 message 含
`block`→`blocked`，否则 `skipped`；无失败节点→`passed`。

## 报告：让不读代码的人能判断

报告只有 `expected / actual / basis` 是不够的——用户仍要翻源码才知道这条断言在验什么、
实际值从哪取的。每条断言必须能回答两个问题：

| 字段 | 回答 | 缺了会怎样 |
|---|---|---|
| `intent` | 这条断言在验什么 | 只能看到「1 == 1」这种无语义的比较 |
| `actual_source` | 实际值取自哪个字段/查询/计算 | 无法核对「比的是不是同一个东西」 |

`actual_source` 只能由用例**显式声明**（`source="response.items[0].weighted"`）。
普通 Python 取值（`resp.json()["a"]["b"]`）无法反推路径，别为此做运行时表达式追踪——
那会把薄 SDK 撑厚。没声明就标「未声明提取位置」，不当作已追溯。

**这两列要在两处同时加**：证据模型与报告模板。只在模板里加会渲染空白（视图层没传），
只在视图里加则模板不显示。改完必须渲染一次真实报告，用 `grep` 确认字段文本确实出现在 HTML 里。

## 证据包门禁：完整性校验与退出码

证据包一旦能被改动，所有下游结论都不可信。校验至少覆盖四项：

```text
manifest.json 里每个文件的 sha256 与内容一致       → 篡改、半写、被替换
(AUTO, 实例) 二元组三件一致，且逐项状态相同        → 各说各话、实例错配、状态错配
二元组无重复                                      → 重复定义（消费方直接拒收）
schema_version 可判定                             → 未知版本必须拒绝，不静默降级
```

**比较粒度是 `(AUTO, 参数实例)` 二元组，不是 AUTO 集合。** 只比 AUTO 集合与 testcase 总数
会漏掉「把实例 b 改成重复的 a」「状态从 passed 改成 failed」这类错配——而报告里的证据链接
正是指向实例级的，错配后链接指向的是另一组参数的结果。
JUnit 侧用 XML 解析而不是正则：要分辨 `failure` / `error` / `skipped`，还要读 `message`
前缀区分 `blocked` 与 `skipped`。

校验函数要能被单独调用（`verify_bundle(dir) -> [问题]`），返回空列表才算通过；
不要写成「读到什么算什么」。

**静态校验的退出码必须区分两类问题**，否则 CI 无法区分「代码要改」和「环境没配」：

```text
0  通过
1  结构问题（用例/配置写错）—— 必须修
2  凭据未提供 —— 未验证，不是失败
```

配套原则：静态校验**只检查当前要用的环境**，不要求所有环境、所有数据源的凭据都齐备，
否则预检查在 CI 里永远过不了。同理，产物渲染（报告）与静态校验都要**只读配置里真正需要的段**
（如 `report`），不要为了取一个字段就做完整配置加载——否则「没配数据库密码」会连报告都打不开。

## 依据的五个维度：写了 `basis` 不等于依据成立

写 `req("REQ-003")` 只表示「声称来源是 REQ-003」。框架无法判断 REQ-003 讲的是不是这个口径，
把它当成已验证，等于给缺陷发通行证。每个断言记五项，任一项不满足都不算已验证：

| # | 维度 | 取值 | 谁判定 |
|---|---|---|---|
| 1 | 来源类别 | `req` / `schema` / `ref` / `measured` / `observed` | 用例声明 |
| 2 | 引用可定位 | 能否解析到具体条目，**必须是明确的 `True`** | 框架自动（`ref` 试导入、`schema` 要求含 `#`、`req` 随 `confirmed` 一起声明） |
| 3 | **依据已确认** | 该来源确实支持这个期望 | **显式确认**，不可自动推导 |
| 4 | 执行结果 | `passed` / `failed` / `error` / `skipped` / `not_reached` | 框架 |
| 5 | 重放自检结果 | `killed` / `survived` / `unsupported` / `replay_mismatch` / `not_run` | 离线检查（**不参与结论归约**） |

```text
已验证           1∈{req,schema,ref} ∧ 2 ∧ 3 ∧ 4=passed
仅声明来源        1∈{req,schema,ref} 但 3 未确认  → 不计入已验证
仅观察            1∈{measured,observed,none}      → 不计入已验证
```

**没有「已证实且抗变异」这一档。** 维度 5 的 `killed` 只说明比较器对某一个具体变异敏感，
不说明这条断言挡得住真实业务错误。把两者合成一个更高强度等级，等于用一个检查工具的结论
给期望值背书——而 `gt 0` 正是同时能拿到 `killed` 又放过后端错误的例子。

确认位是**显式布尔，默认 `False`**（`req("REQ-3", confirmed=True)`）。默认值必须是 False：
反过来「忘了写」会被静默当成已验证，而忘记正是最常见的情形。

三条推论：

- **比较器强弱不决定断言价值**。需求若写「库存必须大于 0」，`greater_than(0)` 配 `confirmed=True`
  就是完整有效的业务断言。同理，**第 5 维也不衡量「能不能抓错」**：它只报告本次变异是否被拒，
  期望值对不对仍由维度 1–3 与独立参考计算回答。
- 断言 `result` 不是 `passed` 就不是「验证完成」，即使依据齐全。未到达、跳过、异常的断言
  都没有完成验证。
- 一条断言都没有的记录不得产生 pass：用例用原生 `assert`、没走 SDK 时，pytest 报 passed
  只说明没抛异常。标 `invalid`，不记通过。
- 维度 2 不能写成 `locatable is not False`：那等于放过 `None`，「尚未核查」与「核查过没问题」
  在报告里长得一样。要求 `locatable is True`，并让每类来源都能真的产出它——`ref` 实际 import
  一次、`schema` 要求 `ref` 含 `#`、`req` 由 `confirmed` 蕴含（核对本身就包含定位）。

## 执行状态与验证结论是两个维度

不要用 `pass / fail / inconclusive / invalid` **替换** `passed / failed / blocked / skipped /
not_run / infrastructure_error`。前者回答「已执行的部分是否支持结论」，后者回答「有没有执行」。
合并成一列之后，跳过、未运行与「无法验证」必然被算进或漏出通过率，两种都错。

推导顺序（确定性，无启发式；顺序本身是契约，改之前先读完整张表）：

```text
1. skipped / not_run / infrastructure_error   → 无结论
2. failed                                     → fail
   ★ 已知业务失败必须排在前提判定之前
3. 前提检查失败（holds=None）                  → invalid
4. 前提不成立（holds=False）                    → inconclusive
5. blocked（且无前提问题）                     → 无结论   ← 漏掉这条会把 blocked 记成 pass
6. 存在 replay_mismatch（重放与原记录矛盾）      → invalid
   ★ survived / killed 都不参与归约，见下文「重放自检」
7. 没有任何断言（原生 assert 未记录）            → invalid
8. 存在未完成断言（error/not_reached/skipped/failed） → invalid
9. 存在未验证依据                               → invalid
10. 其余                                      → pass
```

第 2 步的位置最容易写错：把「前提不成立」放在 `failed` 之前，一条既失败、前提又不成立的
用例会被归为 `inconclusive`，**产品缺陷被洗成「无法验证」**。已知失败的事实优先。
同理第 5 步：只有 `skipped/not_run/infra` 被排除时，`blocked` 会一路落到 `pass`，于是
「被阻塞、没得出结论」的用例在报告里显示为通过。`invalid` 不是产品缺陷，但不得进入可信通过统计。

**这张表的顺位必须与代码 `derive_verdict` 的实际 `return` 顺序一致。** 文档写一套、代码走另一套，
等于给下一个读文档的人一个错误判据：改归约逻辑时同步改表，改表时同步改代码。核对时以函数
**docstring 与 `if` 分支实际位置两处同时为准**——两者不一致时先修代码，不要只改文档。
改完造一条违反新规则的记录，看推导结果是否真按新规则变，这是「改完了」的唯一判据。

按 TC 汇总时**不要对多条用例简单取最弱**：两条用例各自覆盖不同的必需验证项时，合起来是完整
覆盖。正确做法是先按「必需验证项」（每项应有稳定 ID）求覆盖，再由项的结果形成 TC 结论。
`required_assertions` 若只有自然语言、靠断言 `intent` 文本匹配，那是启发式——机器无法区分
「没覆盖」与「措辞不同」，只能当提示。

### 覆盖矩阵：覆盖状态与验证结论分两列

「验到什么程度」和「结果是什么」不是同一件事。一条 TC 完全可以「覆盖完整」而「结果失败」，
塞进一个枚举会让「失败了」和「没验」在报告里长得一样。

```text
覆盖状态                          验证结论
not_implemented  无用例声明该 TC    pass
not_run          有用例但没跑       fail
inconclusive     前提不成立         inconclusive
partial          必需验证项没覆盖全  invalid
unconfirmed      依据未确认         无结论（没执行）
verified         完整且依据已确认
```

- 一个 TC 多条用例：覆盖状态按**项**累计（各覆盖一半 = 完整），验证结论取最弱（fail 优先）
- 一个实例都没得出验证结论时（全部 `blocked`），覆盖状态记 `not_run`，**不得判 `verified`**
- 「豁免」是**标记不是状态**：保留原覆盖状态，只额外记录原因与影响，缺口在报告里不消失
- 覆盖矩阵的输入必须是**计划清单**（描述「应该验什么」），不能从执行结果反推——
  执行结果里根本没有「从未实现」的 TC。没有计划清单时显示「不可计算」，不要编一个完整的矩阵
- **参数实例默认全部要跑到**（`instance_policy: all`）：`a` 通过、`b` 跳过只能算部分验证，
  并写出缺哪个实例。只看 verdict 会把「b 没跑」藏起来；计划显式写 `any` 才放宽
- 判断「依据是否有效」用 `basis.verified`，**不要用断言的 `verified`**——后者还要求断言
  `passed`，拿它判断会把「断言失败」误报成「依据未确认」

## 结果高估的四个层级

证据包的意义是让「多少条通过」这个数字站得住。以下四层任一层漏掉，汇总都会虚高，
而且症状都是「绿得看不出来」：

| 层级 | 失效形状 | 可判据 |
|---|---|---|
| 进程 | 入口脚本调用 `pytest.main()` 但丢弃返回值 | 造一条必失败用例，跑入口脚本，退出码必须非 0 |
| 汇总 | 成功率把 `skipped` 算进分子（`(passed+skipped)/total`） | 分母只能是「真正跑过」的（passed+failed+error），跳过单独列 |
| 条目 | 用例文件加载失败只 `warning` 然后跳过 | 加载失败必须中止收集（`pytest.UsageError`），否则用例数变少、退出码仍是绿的 |
| 断言 | `assert_data` 里非 dict 的项只 `warning` 就放过 | 必须是报错：少一条断言却照常绿，是最难发现的一类 |

这四处的共同点是**失败被降级成日志**。改动后每一处都要有机器可判的回归测试守住
（造失败用例看退出码、造 skipped 看汇总、造标量断言项看是否报错），否则「修好了」无法被守住。

另外记一条反直觉的：`import` 期就取凭据/发请求会让 `--collect-only` 依赖网络。
token 获取应延到 session fixture，保证收集能离线完成——否则 CI 里跑不了静态校验。

## 零回归验证（改动执行链前后）

1. `git stash push -u`（含未跟踪文件）得到原始基线；
2. 跑全量，记下 passed / skipped / failed 与 collected 数；
3. `git stash pop` 恢复改动；
4. 跑全量，用**算术配平**证明差异只来自新增用例：
   `基线 passed + 新增 passed = 当前 passed`，skipped 同理。

不要用「总数差不多」代替配平。少一条 passed 就必须查清它是变成了 skipped、没跑，还是被
新加的过滤条件吞掉——差值能解释才叫零回归。

## 重放自检（负对照）：它是检查工具，不是证据强度

**能发现**：比较器写反（`gt` 当 `ge` 用）、证据里容差/类型/序列化信息丢失、
离线重放与原执行不一致、自定义比较器不可用。

**不能发现**：期望值符不符合业务、断言够不够严、后端算法对不对。

反例（同一组输入，`greater_than(0)`）：

| 输入 | 结果 |
|---|---|
| 后端恒返回 1 | 通过 |
| 负对照令 actual = 0 | 拒绝 → `killed` |
| 业务上错误的正数 999 | 仍然通过 |

这条过宽的断言轻松拿到 `killed`，同时对真实缺陷完全免疫。所以 `killed` 不构成「断言够严」
的证明，`survived` 也不是「业务盲点计数」——断言过宽会 `killed`，变异构造不当也会 `survived`，
框架区分不了。**两者都不参与 verdict 归约。**

### 一致性与负对照是两件事

对每条断言做两次重放，分别记录：

```text
正对照（原始 actual）
  original=passed  replay=passed   consistent
  original=failed  replay=failed   consistent      ← 产品失败，一切正常
  original=passed  replay=failed   replay_mismatch
  original=failed  replay=passed   replay_mismatch

负对照（构造的变异 actual）
  replay=failed  killed
  replay=passed  survived
  构造不出      unsupported
```

**原本失败的断言，重放仍然失败不是异常**——那是它应有的表现。把「产品断言失败」记成重放
错误，等于把正常结果误报成工具故障。只有 `replay_mismatch` 影响结论（证据自相矛盾 → `invalid`），
且必须排在 `failed` 之后：业务失败是事实，不能被「证据可疑」洗成不可信。

判 `killed` 另需两个条件：变红必须由**目标断言**拒绝（`KeyError`、类型错误也算红，但不是
这条断言的功劳），且经过真实的 `${VAR}` / `$cache{}` 解析与提取路径。正对照本身不一致时，
负对照结果无意义，记 `unsupported` 而不是 `killed`。

### 构造器：先做确定的

负对照要围绕**期望与边界**构造，不是把当前值简单改一下：

| 先做 | 留 `unsupported` |
|---|---|
| `eq` / `ne` 同类型 ±1 | 正则：反例不唯一 |
| 边界系列取边界值本身（`> T` → `T`） | `contains`：空串与片段语义歧义 |
| `approx` 容差外一点 | 集合约束：集合外元素可能是非法输入 |
| `status` 200↔500、`len` n±1 | `is_empty`：缺「非空但有意义」的通用反例 |

改当前值不安全：当前值恰好在边界附近时 ±1 可能仍落在通过区间，得到假的「已捕获」。
内置纯函数的边界行为（`> 0` 拒绝 0、接受 1）放**框架单元测试**更确定，不靠证据包重放。

用捕获的响应**离线重放**，不要为每次变异重新请求环境。

### 产物独立，不改原始证据

自检结果写 `assertion-checks.json`，与 `execution.json` 并列：

```text
execution: {path, sha256, execution_id}   ← 绑定被分析的那份证据
comparator_version: "1.0.0"               ← 比较器改了，旧结论不沿用
checks[]: {auto_id, instance, assertion_id, kind,
           original_result, control, mutant, replay_result, outcome}
```

**不得写回 `execution.json`**：会破坏 `manifest.json` 记录的 sha256，让完整性校验报「内容已
被改动」；也混淆了「原始执行事实」与「事后分析结论」。

**不进覆盖矩阵**：自检结论若参与矩阵，一次构造器 bug 就会让一批 TC 显示「未验证」，
把工具问题伪装成测试缺口。

结果档位里不要留 `error` 这种含义模糊的名字，用 `replay_mismatch`——名字直接说清是
「重放与原记录不一致」，而不是「哪里出错了」。也不要用 `falsifiable: true` 这类布尔标记，
它会被读成「已证明」。

## 数据前提必须独立于被测结果

这是最容易把产品缺陷洗成「无法验证」的地方。

错误形状：用接口自己的返回值判断前提。例：用「接口返回的 p50 与 average 相等」判定
「这批数据无法区分两种统计口径」。若后端把两种口径**都实现错**，两值必然相等，于是结果被
归为 `inconclusive`，缺陷被洗掉。

正确链条：**独立样本或受控 fixture → 参考计算确认应有差异 → 再比接口结果**。
并且「样本分布不对称」本身不充分，还要固定分组、加权与过滤口径。

前提不成立时只能声明「本次无法验证该性质」，**不得据此断言无产品缺陷**。

**前提判定要区分三种结果**。把异常也记成「不成立」，等于用实现 bug 掩盖「这条根本没验到」：

| 情况 | holds | 结论 |
|---|---|---|
| 规则返回 True | `True` | 前提成立，继续验证 |
| 规则返回 False | `False` | 前提不成立 → `inconclusive` |
| 规则抛异常（KeyError 等） | `None` | **检查失败** → `invalid` |

字段名写错导致的 `KeyError` 若被当成 `False`，报告会写「数据条件不满足」——看起来像环境问题，
实际是前提根本没检查成功。

- 只有 `status` 断言的用例要再分一层：期望 `4xx/422/404` 的是**输入约束验证**，期望 `2xx`
  的才只是「接口能通」。把两者混成一类会低估覆盖、也会掩盖真实缺口。
- 统计「多少用例没有业务语义」时必须公布分类口径（`gt 0` / `len_gt 0` / `ne ''` 各归哪类）。
  口径不公开，数字无法复现，结论不可用。
- `gt 0`、`len_gt 0` 这一类**不必然**没有业务语义：需求若就是「数量必须大于零」，
  配 `confirmed=True` 它就是完整断言。判据是「期望从哪来」，不是比较器种类。
  真正要避免的是「写不出具体值就用 `gt 0` 糊过去，再声称验过了」——此时正解是去查依据，
  而不是把 `eq 7.197` 降级成 `gt 0`。
