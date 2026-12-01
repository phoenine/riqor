# Requirement Specification Contract

Read this reference only during the Feature Quality `Requirement Specification`
phase or when revising a `requirement_spec` artifact.

## Source fidelity

- `明确来源` (`source_explicit`): an authoritative source states the behavior.
- `用户确认` (`user_confirmed`): an authorized person resolved or added it.
- `待证假设` (`assumption`): no authoritative basis; keep it `待确认` and cite a
  `Q-###`.
- Code, configuration, logs, and runtime observations are implementation
  evidence, not normative requirements without an authoritative source or user
  confirmation.
- Coverage ideas belong in Risk Analysis or Test Points unless the source states
  them as requirements.

Render each Atomic Requirement as:

```markdown
**依据**：<明确来源 | 用户确认 | 待证假设> · <已确认 | 待确认 | 存在冲突> · <精确来源>
```

Use `SRC-###` plus the exact section or record when the source is defined in the
artifact's source table. Do not combine conflicting sources into a confirmed
statement.

## Atomic requirements

- One `REQ-###` describes one independently judgeable obligation or observable
  outcome. Split different triggers, actors, states, branches, outcomes,
  sources, or conclusion states.
- Test values and equivalent examples belong in Test Points and Test Cases.
- Use consecutive `REQ-###` IDs; preserve upstream Feature IDs in `依据` and the
  traceability table. Nested IDs such as `REQ-001-01` are invalid.
- Map every authoritative rule to a requirement or mark it explicitly out of
  scope, conflicting, or pending.
- A confirmed requirement must be based on an explicit source or user
  confirmation, never an assumption alone.

## 裁决表（实现差异 D-### / 待确认问题 Q-###）的裁决与传播

D 表和 Q 表都不是一次性记录。拿给用户逐条裁决时，在表上追加「裁决」列
逐条记录口径并注明日期（不需要关注 / 在验收中确认 / 需要分别设计 /
都需要验证 / 以最新代码为准 / 在测试中验证 / 体现在测试点中 /
验收时再报风险 / 以分支 head 为准 / 已说明……）。Q 表同法。
裁决列记用户的原话口径；自己的调和或解读另段说明，不要写进裁决列——
调和错了会连裁决记录一起错，用户纠正后要返工改表。

裁决后必须向下传播，不能只改表：

- 「体现在测试点中」/「都需要验证」→ 在测试点文档新增 TP，并同步
  「需求覆盖」「风险覆盖」两张映射表与覆盖缺口；缺口措辞与裁决矛盾时
  改写而非并存（例如「待定/待确认」→「已定必验、仅剩环境依赖」）。
- 「以分支 head / 最新代码为准」→ 把相关 Q 条目记为已收敛，避免 D/Q
  两表口径不一致。
- 「需要你确认（QA 核实）/ 问某物到底是什么」→ 用户把条目反抛回来时，用 git
  证据核实后把结论写成表下方一段：是否并入目标分支、旧入口文件是否仍在但
  不再被新路径运行、旧机制→新机制的取代映射、验收裁决（基准取舍，以及承接
  该课题的既有 US/TC）。
- 「有环境 / 已在某地址可查」→ 把覆盖缺口的「环境依赖」条改写为已解除，
  写明 Cloud 侧走哪个 `.env` 分组（根 `.env` 只放工具凭据，`outputs/<project>/.env` 是
  项目项）、内网侧主机与端口，并标注已上线的部署
  形态（随之解锁可实测的部署相关 TP）。
- 裁决改了口径（如「主线」→「并存同级」）后，grep 扫**全部下游产物**的旧
  措辞（主线 / 为基线 / 可选扩展 / 未决 / 待确认）：需求正文基线表、风险范围
  陈述、用例导语与备注、覆盖缺口都可能残留旧口径——只改裁决表和测试点不够，
  正文一处旧措辞就是一处口径不一致，等用户指出来就是返工。

**条目之间可能互相矛盾**（同一件事在 D 表与 Q 表被答成两种口径）：先到代码
里核实事实再调和——配置枚举最能说明关系（传输选择是几选一、不同选项的默认
行为参数是否相同、两种客户端是否同分支交付）。未核实前不要把「都需要验证」
和「以某技术为准」调和成「某某为基线、其余降级为可选扩展」；若代码里两者是
并存同级（两个枚举值/两个客户端并列、运行时按配置选），等级化就是错的。
调和方式在回复里点明，让用户一眼能纠正；不要沉默地二选一。

传播后跑 validate_artifact + traceability_lint + gate 三链确认再交付。

## 需求规格中的生成图（Archify 矢量图，首选）

用户认可在需求文档中补流程图/架构图，工具**首选 Archify**（已安装为
`~/.hermes/profiles/qxzg/skills/archify/`，CLI `node .../bin/archify.mjs`，
矢量渲染、中文零变形、校验门禁），不要用扩散生图模型（中文不可控）。

**工作目录规则（重要）**：每个图的候选目录建在**对应 feature scope 内**，
不要落在 riqor 仓库根——例如 feature `cloud-data-pipeline` 的图放在
`outputs/<project>/features/<月>/<feature>/.archify/<type>-<slug>-<时间戳>/`，
`candidate.json`、`*.html`、回执都留在该目录（后续重生成/修复可复用）。

流程：

1. 选图型：链路→`dataflow`/`architecture`、状态机→`lifecycle`、时间线→
   `timeline`、交互时序→`sequence`、身份/派生/层级关系（如 ID 派生链）→
   `tree`；拿不准就 `archify guide "<场景>" --json`。
2. 在 scope 的 `.archify/<type>-<slug>-<YYYYMMDD-HHMMSS>/` 写 `candidate.json`
   （`meta.output` 指向同目录 html）。**用脚本写：Python dict → `json.dump`**，
   不要用 write_file 直接写超长单行 JSON——文件写入守卫的 JSON 校验对长单行
   中文串会误报 `Expecting ',' delimiter`。然后跑
   `finalize <type> candidate.json out.html --quality showcase --json`，
   按诊断迭代（修改只动 subject 指向的对象），直到 validate/deliver/check/
   browser-check 四门禁全过。
3. 交付：浏览器打开成品 html，导出菜单出 PNG。按钮固定是 `#btn-export`，菜单 `#export-menu` 默认
   `display:none`，先 `document.getElementById('export-menu').style.display='flex'`，再点
   `button[data-format="png"]`——点菜单里包着它的 `Image` 分组 div 不会触发任何下载，看起来像「点了没反应」。
   **连续导出的文件名不区分图**（常都叫图标题里的某个词，如 `oee.png`），第二张会静默覆盖第一张：
   每导出一张就立刻 `shutil.move` 改名进 `<artifact>.assets/`，不要等全部导完再统一搬运。
   **PNG 存 `<artifact>.assets/`**（静态图，与同名产物并列），**html 留在 scope 的
   `.archify/` 候选目录**——`requirement-spec.assets/` 只放静态 PNG，不放
   交互 html。正文用相对路径
   `![标签](requirement-spec.assets/<file>.png)` 引用，并注明交互版 html 的
   `.archify/` 路径。导出后必须自己看图（vision 读一遍）确认中文未变形、标签未截断，
   再写进正文——`finalize` 的四门禁只管几何，不管中文有无掉字。
4. 每处引用旁写明「权威口径以文本图/REQ/代码为准」——图是可视化辅助，
   验收判定不得依赖图。
5. 不要把图插在 Markdown 表格行之间；放在所属表格或章节之后。文本架构图
   保留在产物中作为权威结构。

几何速查（少走弯路，每条都对应一个会 BLOCK 的几何门禁）：dataflow 列距 215、node 112×58、
行 y=[128,242,356,470,584]——**只用 row 0~3**，row 4 的 y=584 直接触发 `dataflow/node-below-area`
（抬高 `meta.viewBox[1]` 也救不回来，页面高度会跟着超视口）。`meta.viewBox` 的宽不是越大越好：
1080 宽会让 `composition/desktop-readability` 失败（1440×900 视口下缩放后字号不达标），920 通过。
节点 label/sublabel 必须塞得进 node 宽度（默认 112，`/oee/areas/{id}` 这类长串就超了）——
超了报 `Label "…" is wider than component`，把细节从 label 挪到 sublabel 或卡片，不要靠加宽 node。
同一阶段向两个下游扇出时，两条 flow 的 label 会叠在一起（`Labels X and Y overlap`），
给其中一条加 `labelDy`（±18）即可，别为了避让改拓扑。
workflow 的空间比 dataflow 紧得多：**3 条 lane 就已经触发 `composition/viewport-height`**
（3 lane / 5 列时 viewBox 720×528，按可用宽度放大到 3296px 宽后 pageHeight 1113 > 900 视口），
压高度只能减 lane——2 lane 才过，加宽 viewBox 无效，因为渲染按可用宽度放大、列越少放得越大。
减到 2 lane 后主干节点必然挤在同一 lane，此时 `width` 压到 52、label 与 sublabel 一并改短
（「选层级」而不是「选区域或产线」，细节进卡片），否则先报 `column-capacity` 再报
`Label … is wider than component`。**异常/缺口分支不要硬塞节点**：2 lane 里每多一个节点就多
一次重叠与连线路由问题，把这些分支写成 `cards`（触发条件 / 现状 / 后果各一条）反而比图上多两个
节点更好读；图只画主链路，异常口径留在正文 REQ 与 D 项里。同 lane 相邻列按 80px 列距排，节点 `width` 要 ≤52
才留得出 28px 净距（默认 92 直接重叠）；节点缩窄后 label 与 sublabel 必须同步缩短。
异常/缺口节点放进独立 lane 或隔一列，否则 `column-capacity` 继续报重叠；边标签压到节点上时
用诊断给出的 `labelAt` 坐标定点。
**只报 `composition/desktop-readability` / `composition/viewport-height` 而不带 subject 时，不要用
`deliver` 单独跑一遍来自证清白**：`deliver` 不复跑这两道组合门禁，会对同一份 candidate 返回空诊断，
看起来「换条命令就好了」。真实判据在诊断的 `evidence` 里——`viewBoxWidth` 与 `svgWidthPx` 决定缩放比、
`pageHeightPx` 与视口 900 的差决定超没超，按这三个数改几何（缩 viewBox 宽、减 lane、压 node 宽），
改完仍以 `finalize` 的四门禁为准。
`via` 点必须与锚点共轴（同 x 或同 y）；竖直邻居间连线用 right→right 外侧绕行；
lifecycle `schema_version`=3 且 mainPath 必须沿真实迁移；sequence 消息 y 间距
≥28px、segment 边界离消息 ≥4px；timeline 的 kind 枚举
default/change/alert/action/recovery；tree 的 `schema_version`=1、节点字段
`id/label/parent/sublabel`（可选 `collapsed/sources`）——单父约束下要表达
「多来源合成同一身份」（如 source_key→fact_key 由若干字段派生）时，在每个
来源节点下**重复**该派生节点，并在 sublabel/卡片里注明它们是同一身份。

旧生图模型流程图（wan2.7 等）仅在用户明确要求时使用，交付时必须请用户
目检中文错字/乱码。

## Artifact workflow

Create the artifact from `templates/artifacts/requirement-spec.md.tmpl` with
`agent-next scaffold`. Before completing the phase, run:

```bash
agent-next gate --project <profile> --run-id <run-id> --artifact-id <artifact-id> --mark-ready
```

The Gate validates the template, Atomic Requirement fields, source fidelity,
traceability, predecessors, and recorded evidence.
