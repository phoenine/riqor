<p align="center">
  <img src="docs/images/2.png" alt="rigor 标志" width="520">
</p>

# Riqor（Agent-next）

<p align="center">
  <a href="README.md">English</a> | <strong>简体中文</strong>
</p>

Riqor 是一套面向软件测试全过程的 AI 工作台，用来规划、产出并验证测试工作。你可以从手头已有的任何材料开始——PRD、需求文档、代码变更、Bug、发布基线或现有测试用例——然后直接告诉 Riqor 想完成什么。它会识别可以复用的内容、指出缺少的信息，并逐步形成可评审的测试产物。

你不需要先理解内部工作流，也不必从固定阶段开始。Riqor 会把需求、风险、测试点、测试用例、自动化、执行证据和报告连接起来，让测试结果在项目持续变化时仍然可以追溯。

常见使用场景包括：

- 为新功能分析风险并设计测试；
- 针对 Bug 或代码变更规划回归范围；
- 组织发布验收及其支撑证据；
- 从已评审的测试用例准备 API 自动化。

Riqor 可以在 Codex、Hermes Agent 等 Agent 环境中使用：Agent 负责对话、理解和分析，底层的 `agent-next` CLI 负责记录工作流状态、检查依赖并执行质量门禁。远程写入和共享环境变更仍然需要用户明确确认。

### 设计与文档

Agent-next 是 Riqor 背后与具体项目无关的工作流引擎。完整链路见 [Shop Platform 快速入门](docs/quickstart-shop-platform.md)；契约在 `schemas/`，能力在 `workflows/`，Agent 指令在 `skills/`。整个项目统一复用同一套 Workflow、Skill、Run State、Stage Gate、模板和校验器链路，不维护另一套并行执行模型。

## 架构概览

Core 包含路径解析器、阶段路由器、Run State 写入器/Schema/迁移器、模板复制器、产物校验器、测试用例校验器、Stage Gate，以及以下与项目无关的能力：

- Project Profile
- 产物元数据
- 声明式 Capability
- 声明式 Workflow 清单与 Stage Gate 规则
- 经 Schema 校验的自动化 Provider
- 知识库初始化布局
- 产物盘点与过期状态传播
- 感知 scope 的依赖规划

仓库提供通用的 `requirement-analysis`、`test-analysis`、`test-case-design`、`automation`、`test-execution`、`reporting`、`release-acceptance` 和 `zentao-sync` Skills。Capability 会引用其权威的 Workflow、Phase 和 Skill。每个 `workflows/<id>/workflow.yaml` 负责定义阶段顺序、文档、输出 scope 目录以及分阶段的 Gate 规则。自动化 Skill 通过经过 Schema 校验的 `provider.yaml` 暴露能力；Doctor 与准备流程共用同一个加载器。

产品专属的自动化与数据规则应放在下游 Project Profile 或私有扩展包中，而不是本仓库。`inventory`、`run`、`status`、`explain`、`scaffold` 和 `gate` 使用同一条执行链。产物身份、修订版本和可追溯信息保存在 `outputs/<project>/runs/`，与该项目的交付物放在同一个工作区。本项目不开发并行的 Adapter SDK 或第二套执行状态模型。

## 已迁移的执行基础设施

统一 CLI 之后，兼容命令仍可直接运行：

```bash
python -m tools.run_state --help
python -m tools.copy_template --help
python -m tools.validate_run_state --help
python -m tools.stage_gate --help
```

创建新的 Run State 时，请使用 Project Profile 标识，而不是旧的 product line：

```bash
python -m tools.run_state \
  --run-id demo \
  --project-id shop-platform \
  --track storefront \
  --entry feature-quality \
  --phase Intake
```

## 安装

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
cp .env.example .env
```

只填写本地实际需要的配置值。根目录 `.env` 放所有项目共用的工具凭据（禅道、GitLab、飞书）；每个项目自己的环境变量放在 `outputs/<project>/.env`（与该项目产物同目录），只对该项目覆盖根目录的值。CLI 不会覆盖当前 shell 或 CI 已提供的环境变量。各组都是可选的：用到哪类来源就填哪组，其余留空。`agent-next env --advise` 列出识别到的组、对应 CLI 与 skill，`env --declared` 显示 `.env.example` 声明的全部键名，`env --project <id> --group ZENTAO` 检查单组状态且不暴露值。

## 在 Codex 或 Hermes 中使用

Agent-next 将面向 Agent 的 Skills 与确定性的本地 CLI 组合在一起。完成上述安装后，通过跨 Agent 通用的项目目录暴露仓库内置 Skills：

```bash
mkdir -p .agents
ln -s ../skills .agents/skills
```

请在仓库根目录执行这些命令。软链接让 Skill 继续保留在源码位置，因此 `skills/` 中的更新会立即对 Agent 生效。如果 `.agents/skills` 已存在，请有意识地复用或替换它，不要重复执行链接命令。

或者，直接指挥你的Hermes安装当前项目中的skills

### Codex

在仓库中启动 Codex，使用 `/skills` 确认 `agent-next` 可用，然后通过 `$agent-next` 显式调用；也可以直接描述匹配的测试工程任务，让 Codex 自动选择该 Skill：

```text
$agent-next 盘点现有输入，并为 checkout 的 test_cases 目标制定计划
```

Codex 还会读取仓库中的 `AGENTS.md`，其中定义了项目契约和必须执行的验证命令。

### Hermes Agent

Hermes 会发现 `.agents/skills` 下的项目级 Skills。首次使用时信任当前克隆仓库，然后启动新会话，通过斜杠命令调用路由 Skill：

```bash
hermes skills trust
hermes chat -q "/agent-next 盘点现有输入，并为 checkout 的 test_cases 目标制定计划"
```

路由 Skill 只会加载当前工作流所需的下游 Skills。随后，两种 Agent 宿主都可以通过 `agent-next` CLI 完成盘点、规划、Run State 管理、产物创建和 Stage Gate 校验。远程写入、共享环境执行和共享数据变更仍然必须经过显式确认。

关于宿主端的具体行为，请参阅官方 [Codex Skills 文档](https://developers.openai.com/codex/skills)和 [Hermes Agent Skills 文档](https://github.com/NousResearch/hermes-agent/blob/main/website/docs/user-guide/features/skills.md)。

## 验证示例项目

```bash
agent-next doctor --project config/project.example.yaml
```

预期结果：

```text
OK project shop-platform
OK knowledge index outputs/shop-platform/knowledge/_index.md
OK capabilities 23
OK artifact templates 16
```

## 初始化新项目

创建一个带有标准知识目录结构的空项目：

```bash
agent-next init \
  --project-id my-product \
  --name "My Product" \
  --track web \
  --track backend \
  --default-track backend
```

初始化时注册已有的背景文档：

```bash
agent-next init \
  --project-id my-product \
  --name "My Product" \
  --source docs/product-prd.md
```

源文件必须已经位于仓库根目录下。它们会被登记到 `outputs/<project-id>/knowledge/_sources.yaml`，但不会被视为已经确认的知识。`init` 拒绝覆盖已有的 Project Profile 或知识根目录。

Profile 写在 `config/<project-id>.yaml`，同时生成 `outputs/<project-id>/.env.example`，列出该项目专属的环境变量。所有接受 `--project` 的命令也接受裸的 Profile id，因此一个仓库可以并存多个项目而不用写长相对路径：

```bash
agent-next doctor --project my-product
agent-next plan --project my-product --workflow feature-quality --scope checkout --goal test_cases
```

需要生成 API 自动化代码的项目，在 Profile 里声明：一条 `repositories.automation` 条目加一个 `integrations.<name>`，写明 capability 与 skill。`init` 不再替用户写这段——Profile 才是「这个项目拥有哪些仓库」的声明处。自动化分类审核完成后，用以下命令准备精简的消费端项目：

```bash
agent-next prepare-automation \
  --project iot-ops \
  --classification-artifact AUTO-CLASS-001 \
  --test-cases-artifact TC-SUITE-001 \
  --implementation-artifact AUTO-IMPL-001 \
  --run-id automation-login
```

两个输入产物必须已经登记并处于 ready 状态。只有目标为 `api` 或 `hybrid` 的 `A0`、`A1` 行会触发准备流程，而且所有符合条件的行都必须将所选仓库声明为目标位置。

所选 Skill Provider 会创建 `outputs/iot-ops/repositories/automation/iot-ops-api-test` 并解析固定版本的依赖。随后命令会在同一 Run State 中创建草稿状态的 `automation_implementation` 产物。离线创建脚手架时使用 `--no-install`。

项目知识对用户而言是可选的。`init` 会创建一个空的内部上下文骨架，因此新项目可以只从描述或 PRD 开始。当需求工作发现稳定、可复用的知识时，请基于 `templates/knowledge/knowledge-proposal.yaml.tmpl` 记录提议文件：

```bash
agent-next record \
  --run-id checkout-requirement \
  --knowledge-proposal outputs/shop-platform/runs/checkout-requirement/order-timeout.yaml

agent-next knowledge \
  --project config/project.example.yaml \
  --run-id checkout-requirement \
  --source-artifact REQ-checkout-001
```

第二个命令只预览名称和目标路径。如果用户明确选择“确认需求并持久化知识”，再使用 `--confirm` 应用列出的提议；仅确认需求会让这些提议继续保持 proposed 状态。提案来源可以是 `requirement_spec`、`change_scope`、`bug_report`、`regression_report`；后三种要求同一 run 内有 passed 的 `execution_record`，缺陷或变更的结论要等验证落地才进知识库。

已有页面不会被隐式覆盖。要改一页，提案写 `intent: revise` 与目标页当前的 `target_revision`（`sha256:...`）；旧正文归档到 `knowledge/.history/`，版本不匹配会被拒绝。

同一个 `record` 命令可以记录结构化的 Stage Gate 证据，无需直接使用兼容版 Run State 脚本：

```bash
agent-next record \
  --run-id checkout-risk \
  --repository kind=dev,name=shop,path=outputs/shop-platform/repositories/product/shop,commit=<sha> \
  --repository-evidence repo=shop,evidence_type=commit,reference=<sha>,supports=RISK-001 \
  --required-env api \
  --checked-env api \
  --target staging \
  --confirmation id=CONF-001,action=shared_environment_execution,status=confirmed \
  --trace from=REQ-001,to=RISK-001,relation=analyzed_by
```

## 盘点产物并规划目标

每个项目拥有一个工作区 `outputs/<project>/`：交付物按 scope 直接放在下面，运行状态、知识库与仓库副本与它们并列：

```text
outputs/<project>/
├── features/<requirement-name>/     # 交付物
├── runs/<run-id>/                   # state.json、artifacts/*.json
├── knowledge/                       # 知识库与 _index.md、_sources.yaml
└── repositories/{automation,product,tools}/<name>/
```

产物元数据位于 `outputs/<project>/runs/<run-id>/artifacts/*.json`。每个产物都属于一个 `scope_id`，例如功能、缺陷或发布 scope。

```text
outputs/<project-id>/features/<requirement-name>/requirement-spec.md
outputs/<project-id>/features/<requirement-name>/risk-analysis.md
outputs/<project-id>/features/<requirement-name>/test-points.md
outputs/<project-id>/features/<requirement-name>/test-cases.md
outputs/<project-id>/bugs/<bug-id-or-name>/regression-report.md
outputs/<project-id>/releases/<version>/acceptance-report.md
```

面向用户的文件名刻意不包含 Artifact ID 和修订版本。

```bash
agent-next inventory \
  --project config/project.example.yaml \
  --scope checkout

agent-next plan \
  --project config/project.example.yaml \
  --workflow feature-quality \
  --scope checkout \
  --goal test_cases
```

示例初始只有一个 ready 状态的 PRD。因此，计划会说明 Intake Gate，以及到达 `test_cases` 目标所需的四个产物生成步骤。计划总是从工作流的第一个阶段开始，并覆盖到目标阶段为止的每个阶段门禁，因为每个门禁都要求前一阶段已通过；产物已存在的阶段会显示为只做门禁的步骤。安装多个 Workflow Pack 时，必须使用 `--workflow <pack-id>` 选择一个；Agent-next 不会代替用户猜测。

每个步骤还会把所需的外部输入写成 `id@revision`。同一类型有两个 ready 产物时，计划不会替用户挑，而是阻塞到选定一个版本为止。

不带 `--run-id` 的 `plan` 是只读操作。带 `--run-id` 时，它把目标、步骤、scope 和复用产物的 `id@revision` 写入该 run。目标 run 必须已经存在，并与 Project Profile、Workflow Pack 和既有计划的 scope 一致。进入计划阶段时，`run` 会关联指定版本的产物供门禁检查。版本已失效或旧计划尚未记录复用版本时，重新运行 `plan --run-id`。

## 准备运行、创建产物并校验阶段

从计划中的 Intake Gate 开始。该命令会记录权威的 Workflow、Phase、所需 Skills 和哈希凭据，但不会执行远程操作：

```bash
agent-next run \
  --project config/project.example.yaml \
  --workflow feature-quality \
  --capability feature-intake \
  --run-id checkout-requirement \
  --track backend

agent-next record \
  --run-id checkout-requirement \
  --knowledge-plan-status not_needed \
  --knowledge-plan-summary "The current project knowledge is sufficient" \
  --knowledge-used path=skills/requirement-analysis/references/intake-sources.md,purpose=intake \
  --note intake_input:PRD-checkout-001

agent-next gate \
  --project config/project.example.yaml \
  --run-id checkout-requirement
```

Intake 通过后，将同一个 Run State 推进到第一个产物生成步骤，并根据其声明的模板创建脚手架：

```bash
agent-next run \
  --project config/project.example.yaml \
  --workflow feature-quality \
  --capability requirement-specification \
  --run-id checkout-requirement \
  --track backend

agent-next scaffold \
  --project config/project.example.yaml \
  --workflow feature-quality \
  --capability requirement-specification \
  --scope checkout \
  --artifact-id REQ-checkout-001 \
  --run-id checkout-requirement \
  --source-artifact PRD-checkout-001@1 \
  --track backend
```

填写生成的 Markdown，更新 Workflow 阶段要求的 Run State 证据，然后执行校验：

```bash
agent-next gate \
  --project config/project.example.yaml \
  --artifact-id REQ-checkout-001 \
  --run-id checkout-requirement \
  --mark-ready
```

`scaffold` 会委托继承的托管模板复制器，并在同一个 Run State 中登记产物。`gate` 会委托产物类型校验器和严格的 Stage Gate；通过时把 `validation: passed` 写回 Run State 与 manifest；失败时只把失败记入 `gate_results` 并追加事件，不改写已经通过的产物判定；它还会核对 `plan`/`current_capability` 与当前相位是否一致。兼容命令会从 `outputs/<project>/runs/` 下的 state 文件推断仓库根目录；传入 `--root <repo>` 可以覆盖这次推断。`--mark-ready` 只发布单个产物，缺 `--artifact-id` 会被拒绝。如果模板未填写或仍含占位符、上游修订版本发生变化、源产物未 ready、前置阶段未通过，或者缺少要求的知识/仓库/确认凭据，它都会拒绝将产物标记为 ready。发布时会记录交付物的 SHA-256。内容变更后重新发布会递增 revision，依赖旧版的下游产物保持 stale。

发布绑定 run 当前所处的阶段：由更早阶段产出的产物会被拒绝，并指出它属于哪个阶段，后续阶段不能顺手替它发布。要重做已发布产物，用 `scaffold --revise` 重开（同一 id、正文保留、revision 递增、清掉发布判定），在它自己的阶段重新发布。

阶段门禁还会在上游升版时失败：产物钉住 `PRD-001@1`、而清单里已是 revision 2 时，会报 `pins PRD-001@1, but PRD-001 is at revision 2`。用 `scaffold --revise --source-artifact PRD-001@2` 记录新来源后重新发布；已登记的输入用 `register --revise` 升版。

同一类型有多份 ready 候选时，`plan` 会停下而不是替你猜。用 `plan --input PRD-002@1`（可重复）选定计划要用的那一个，步骤里的 `INPUTS` 会记下这个精确 revision。

查看实时状态和每个阻塞原因：

```bash
agent-next status --run-id checkout-requirement
agent-next explain --run-id checkout-requirement
```

### 对比已发布的技能与本地 profile

`python -m tools.agent_next skills` 把本仓库与仓库外的 skill profile 做只读对比，
两边都不写。profile 根必须显式给出：

```bash
.venv/bin/python -m tools.agent_next skills \
  --profile-skills ~/.hermes/profiles/<profile>/skills
```

`--extra-skills` 列出只在 profile 里的技能，`--ignore <file>` 接受
`skill/path/reason` 行，`--fail-on-drift` 让有差异时返回退出码 1，供 CI 使用。

## 按 Feature 拉取仓库

Profile 只需保留项目级配置，公司 GitLab 地址和认证放在共享 `.env`。Profile 声明了
`repositories` 且带 `forge.env_group: GITLAB` 时，克隆地址由 `.env` 的
`GITLAB_BASE_URL`、`GITLAB_PROJECT_NAMESPACE`、`GITLAB_PRIVATE_TOKEN` 推导；
`--dry-run` 在克隆前打印解析结果。某个 Feature 需要特定源码时，为已创建的 Run 选择仓库：

```bash
agent-next env --project my-project --advise
agent-next repositories --project my-project --run-id feature-checkout --dry-run \
  --repo 'id=api,url=https://gitlab.example.com/team/api.git,branch=main'
agent-next repositories --project my-project --run-id feature-checkout \
  --repo 'id=api,url=https://gitlab.example.com/team/api.git,branch=main' \
  --repo 'id=web,url=https://gitlab.example.com/team/web.git'
```

`--repo` 可重复。成功后会把每个 checkout 的路径和实际 commit 写入 Run State。
各 Run 的检出放在 `repositories/product/<run-id>/` 下，可以独立使用不同分支。
`repositories --project <id> --only <repo-id>` 只同步 Profile 清单的子集，
`--dry-run` 显示推导出的远端。

## 运行测试

```bash
.venv/bin/ruff check .
.venv/bin/python -m unittest discover -s tests -p 'test_*.py'
.venv/bin/python -m tools.agent_next doctor --project config/project.example.yaml
```

CI 在 Python 3.12 上跑这三条命令。`tests/test_smoke_pipeline.py` 会在临时工作区里用仓库自带示例走完整链路（登记 → Intake 门禁 → 需求说明书 → 发布产物 → doctor），跨模块路径因此也纳入单元测试。

## 仓库结构

```text
config/               Project Profile 注册信息
outputs/              项目工作区：交付物、运行状态、知识库、仓库副本
workflows/            声明式工作流能力
skills/               面向 Agent 的工作流指令
templates/            知识与产物的托管 .md.tmpl 源文件
schemas/              公开的 JSON Schema 契约
tools/                Core 引擎、校验器、状态工具和 CLI
examples/             文档使用的示例输入
docs/                 快速入门与配图
tests/                单元测试和契约测试
```

仓库本身就是运行时边界。Core 代码有意放在 `tools/` 中，不存在独立的 `src/agent_next/` 包目录。可编辑安装只为当前 checkout 提供 `agent-next` 命令。
