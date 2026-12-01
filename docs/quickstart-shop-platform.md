# Shop Platform：15 分钟上手

本指南用仓库自带的 `shop-platform` 示例走完整条链路：看环境 → 建项目与知识库 →
登记输入 → 规划并执行 Run → 写知识库 → 拉取声明的仓库。Agent 负责读 Skill、分析内容；
`agent-next` CLI 只做确定性的事：记录状态、检查依赖、执行门禁、写清单。

CLI 不会替用户臆造需求、执行共享环境操作或写入外部平台；所有远程写入和共享环境变更
仍需用户明确确认。

## 0. 先看环境里能用哪些工具

Agent 开工前读 `.env`，确认哪些来源可用——这一步不要求任何组都填：

```bash
agent-next env --advise
```

每行给出 `READY`/`CONFIGURED`/`MISSING`、对应 CLI 与 skill，以及还缺哪些键。没填的组
只是说明该工具不参与本次工作。要看原始声明与逐键状态，用 `agent-next env --declared`。

技能可以声明自己依赖哪个环境组（`skills/<name>/SKILL.md` 前言的 `requires_env`），
`--advise` 会据此把「这个组有配置、可用哪个 skill」一起列出来。

## 1. 项目与输入

项目配置放在 `config/<project-id>.yaml`；仓库里的示例以路径形式给出：

```bash
agent-next doctor --project config/project.example.yaml
agent-next inventory --project config/project.example.yaml
```

`doctor` 检查路径、知识库与模板；`inventory` 显示每个输入的状态、版本与失效原因。
示例仓库初始没有任何已登记产物，先把 checkout 的 PRD 登记成 ready 输入：

```bash
agent-next register \
  --project config/project.example.yaml \
  --artifact-id PRD-checkout-001 \
  --type prd \
  --scope checkout \
  --content examples/shop-platform/docs/checkout-prd.md \
  --track backend \
  --ready
```

登记后 `inventory` 显示 `READY PRD-checkout-001`。下游引用必须带版本，例如
`PRD-checkout-001@1`。

新项目可以用 `init` 生成，项目规模不大时可以完全不要 tracks：

```bash
agent-next init --project-id shop-platform --name "Shop Platform" \
  --track web --track backend --default-track backend
```

有 tracks 时，登记与创建产物都要写 `--track`，且必须是项目声明的值。

## 2. 知识库

`init` 生成 `outputs/<project>/knowledge/` 骨架：L1 路由页 `_index.md`、
`_sources.yaml`、`_gaps.md`、`README.md`、`_page-template.md`，以及
`domains/general/_index.md`。空库跑 `doctor` 也是全 OK。

写一页正文：

1. 复制 `_page-template.md` 到 `domains/<domain>/<slug>.md`，替换占位符；
   frontmatter 的 `sources` 每条都要 `locator` + `revision`，`last_verified` 写带引号的
   `"YYYY-MM-DD"`；
2. 在该域 `_index.md` 的「业务行为清单」里加一行（页面列写文件名）；
3. 重新生成 `backlinks.md`：`python -m tools.knowledge backlinks --knowledge-root
   outputs/<project>/knowledge`（`knowledge --confirm` 也会顺带生成）。

`doctor` 会校验这些一致性，缺行或缺反向链接都会报错。

### 提案 → 确认

Agent 不在正文里直接写知识库，而是先写提案，由 Run State 记录：

```bash
agent-next record --run-id checkout-requirement \
  --source-artifact REQ-checkout-001@1 \
  --knowledge-proposal proposals/checkout-rules.yaml
```

提案文件至少要写 `path`、`type`、`title`、`content`、`source_artifact`。确认时才落盘：

```bash
agent-next knowledge --source-artifact REQ-checkout-001 \
  --confirm --confirmed-by <你的名字>
```

来源类型支持 `requirement_spec`、`change_scope`、`bug_report`、`regression_report`；
后三种要求同一 Run 有 **passed 的 execution_record**——缺陷或变更的结论要等验证落地
才能写进知识库。

### 修订既有页

页面已经存在时，提案写 `intent: revise` 和 `target_revision`（目标页当前字节的
`sha256:...`），确认时校验版本，旧正文归档到 `knowledge/.history/`：

```yaml
path: domains/product/order-rules.md
intent: revise
target_revision: "sha256:...."
content: |
  …新的全文…
```

`target_revision` 对不上会拒绝，防止覆盖别人刚改过的那一版。

## 3. 规划并执行功能测试

```bash
agent-next plan \
  --project config/project.example.yaml \
  --workflow feature-quality \
  --scope checkout \
  --goal test_cases
```

计划从工作流第一相位列到目标相位（中间相位不能跳，前序门禁要求前一阶段已 passed）。
同一类型有多个 ready 输入时，用 `--input PRD-checkout-001@2` 指定；加 `--run-id` 会把
计划写进 Run State，并钉住外部输入的版本，后续 `run`/`scaffold` 不能绕过。

先完成无产物的 Intake Gate：

```bash
agent-next run \
  --project config/project.example.yaml \
  --workflow feature-quality \
  --capability feature-intake \
  --run-id checkout-requirement \
  --track backend \
  --goal test_cases

agent-next record \
  --run-id checkout-requirement \
  --knowledge-plan-status not_needed \
  --note intake_input:PRD-checkout-001
```

`record` 的列表值用 `|` 分隔（例如 `--knowledge-used a,b` 用
`--knowledge-used a|b`）；`--` 逗号分段会得到明确提示。

Intake 通过后，同一 Run State 里创建第一个产物：

```bash
agent-next gate --project config/project.example.yaml --run-id checkout-requirement

agent-next run --project config/project.example.yaml \
  --workflow feature-quality --capability requirement-specification \
  --run-id checkout-requirement --track backend

agent-next scaffold --project config/project.example.yaml \
  --workflow feature-quality --capability requirement-specification \
  --scope checkout --artifact-id REQ-checkout-001 \
  --source-artifact PRD-checkout-001@1 \
  --run-id checkout-requirement --track backend
```

Agent 按该阶段的 Skill 填内容；`status`、`explain` 看阻塞；`gate` 校验证据、前置产物
与正文。通过时该阶段产物的 `validation` 记为 `passed` 并回写 manifest；`ready` 仍是
显式发布动作：

```bash
agent-next gate --project config/project.example.yaml \
  --run-id checkout-requirement \
  --artifact-id REQ-checkout-001 \
  --mark-ready
```

发布绑定「当前阶段 = 产物生产阶段」。已发布的产物不能在同一阶段再改；要出新版：

```bash
agent-next scaffold ... --artifact-id REQ-checkout-001 --revise \
  --source-artifact PRD-checkout-001@2
```

`--revise` 把 manifest 升到下一个 revision、状态回到 draft，正文由 Agent 更新后重新
走 gate。

## 4. 拉取项目声明的仓库

profile 里 `repositories` 非空时，配置 `forge.env_group`（如 `GITLAB`），去掉重复的
host/token：

```bash
agent-next repositories --project config/project.example.yaml --dry-run
agent-next repositories --project config/project.example.yaml
```

`.env` 提供宿主与凭据：`{GROUP}_BASE_URL`、`{GROUP}_PROJECT_NAMESPACE`（或
`{GROUP}_OWNER`）、`{GROUP}_PRIVATE_TOKEN`（或 `{GROUP}_TOKEN`）。URL 由这三项推导，
`--dry-run` 打印解析出的完整地址，克隆前就能确认没指错。单个仓库也可以用
`remote.url` 覆盖。token 通过 `http.extraHeader` 传入，不进入命令行参数；HTTP 主机
只有声明在 `.env` 的 forge 才允许携带 token。

## 5. 登记已有的外部输入

Release 基线、外部 PRD 等不是 Agent 生成的内容，登记而不是复制：

```bash
agent-next register --project config/project.example.yaml \
  --artifact-id BASELINE-checkout-001 --type release_baseline \
  --scope checkout-release \
  --content examples/shop-platform/docs/checkout-prd.md \
  --track web --track backend --ready
```

同 id 需要升级时加 `--revise`；登记只写 `outputs/<project>/runs/<run-id>/artifacts/`
下的元数据，文件本体必须已在仓库内。

## 6. 规划 Release 验收

```bash
agent-next plan --project config/project.example.yaml \
  --workflow release-acceptance --scope checkout-release --goal acceptance_report
```

只有 Release 基线时，计划为 `release_scope → acceptance_plan → execution_record →
acceptance_report`。其他 scope 的需求说明、风险分析、测试用例会列为 optional missing，
是否纳入由 Release 负责人在验收计划里记录。

## 7. 阅读结果与下一步

- `agent-next status --run-id <run-id> [--project <id>]`：当前阶段与 Gate blocker；
- `agent-next explain --run-id <run-id>`：所需 Skill、产物与阻塞原因；
- `outputs/<project>/`：知识库、运行记录与产物；`examples/shop-platform/docs/` 只有
  示例输入与「通过的范围」。

命令显示 `BLOCKED` 时，先按输出补齐缺失输入或证据；blocker 不是可绕过的警告。
