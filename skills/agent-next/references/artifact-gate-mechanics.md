# agent-next 产物与 gate 机制速查

跑 bug-regression / feature-testing 这类多 phase 工作流时，大部分返工不是内容问题，而是被 `validate_artifact` 与 `gate` 的机械要求挡回来。按下面顺序做，可以少跑好几轮。

## 顺序：注册 → 写内容 → 校验 → gate

1. `agent-next run --project <project> --workflow <workflow> --capability <capability> --run-id <id>` 准备当前阶段。
2. 用 `agent-next scaffold` 创建模板和对应的 manifest、Run State 条目，填好产物内容。
3. 用 `agent-next gate --project <project> --run-id <id> --artifact-id <ID>` 校验产物和当前阶段。
4. 确认可供下游使用后，加 `--mark-ready` 发布：`--mark-ready` 只发布单个产物，必须与 `--artifact-id` 同用，单独给会直接 `BLOCKED --mark-ready requires --artifact-id`。没有产物的阶段用 `agent-next gate --project <project> --run-id <id>`（不带 `--artifact-id` 时必须给 `--run-id`，否则 `BLOCKED gate requires --run-id`）。

要点：

- **跳过第 2 步就等于没产物**。`gate` 判的是 state 里登记的 artifact 类型，自己手写的 md 文件不会自动登记，会得到 `BLOCKED ... requires artifact type: change_scope` 这类提示。
- 发布绑定当前阶段：产物由更早阶段产出时，`--mark-ready` 报 `produced in phase <X>, not the current phase <Y>`。要重做，用 `agent-next scaffold --revise` 重开同一 id（保留正文、revision+1、清掉发布判定），在它自己的阶段重新发布；普通 `scaffold` 撞到已存在的 id 会提示加 `--revise`。
- 已登记产物原地修订后重新校验。接入尚未登记的文件，按 [Run State 恢复](run-state-recovery.md) 创建 manifest 和 Run State 条目。
- `gate` 会**重新校验所有已登记的 artifact**。所以后面某个 phase 的模板如果还停在未修改状态，会以 `<ID> template validation: artifact still matches the untouched managed template` 的形式挡住**当前** phase。先写内容，再 gate。
- 模板自带的节标题是硬要求（例如 change-scope 必须有 `## 变更文件`）。删节会被 `missing template section` 挡回。
- 正文里不能留尖括号占位（`<name>`、`<path>`）。校验器把它们判成「未解析占位符」，直接 FAILED。用自然语言写（「同名条目」「路径」）。

## 无法清除的误录：重建 run

`record` 是追加语义，`--knowledge-used` / `--trace` 录错没有删除参数。尤其 `--knowledge-used` 的路径有硬约束：

- 只能落在 Project Profile 的 `knowledge.root`（默认 `knowledge/`）下，或 `skills/` 下任一带 `references/` 段的路径；绝对路径直接拒；
- 路径必须是**仓库内存在的文件**。装在 profile 目录下、仓库 `skills/` 里没有同名的私有技能，写进去会被判 `path does not exist` 并永久 BLOCKED。

需要重建时，先备份 Run State 和 manifest，再按 [Run State 恢复](run-state-recovery.md) 登记现有产物并逐阶段补录真实证据。迁移前核对下游是否引用原产物 ID 和 revision。

## 各 phase 靠 note 前缀开闸

`gate` 除了 artifact，还按 note 前缀判条件，缺一条就 BLOCKED：

- `bug_intake:` / `bug_surface:` —— Bug Intake 阶段（`bug_surface` 取 `frontend` / `backend` / `other`）
- `decision_path:` —— 覆盖匹配后的决策
- `regression_strategy:` —— 回归计划
- `repository_not_applicable:` / `optional_skip:<phase>:` / `data_injection:` —— 对应的豁免或跳过
- `knowledge_not_applicable:` —— 阶段规则 `knowledge: true` 但确实没有可用知识时的豁免 note。`--knowledge-used` 是 `record` 的旗标，不能当 note 前缀写；两者满足其一即可放行（bug-regression 的 Bug Intake / Change Scope / Impact Analysis / Coverage Match 与 feature-quality 的 Intake / Requirement Specification / Risk Analysis / Test Design 都要求 knowledge）。

跑完用例进入测试设计阶段，还需要把 `skills/test-case-design/references/` 下三个方法文件登记进 `knowledge_used`，否则用例阶段 gate 不过。

## 内容取值与交叉引用

- `risk-analysis` 的 **Risk Type 是枚举**：`availability_resilience` / `compatibility` / `configuration` / `data` / `functional` / `integration` / `observability` / `performance` / `security` / `state` / `usability`。自造的 `data_exposure`、`authorization`、`process` 会被直接打回。
- **不要在早期产物里引用还没生成的 ID**。risk-analysis 里写 `TC-001` 而 test-cases 还没写，`traceability_lint` / `gate` 会报 `dangling_reference`。用例成形之前一律用散文指代（「原话术第一句」「历史追问」）。
- `--trace` 只有匹配 `REQ` / `RISK` / `TP` / `TC` / `AUTO` / `BR` / `Q` / `SRC` 加数字的端点会被校验（`from`、`to` 都查）：必须在本 run 的产物正文里有同名定义，否则 `dangling_reference`。`EXECREC-###` 这类不在口径内的端点只被记录、不校验；`RA-###` 会报 `unsupported_reference`。所以 trace 指向执行记录时，靠 execution-record 正文自己写清 EXEC 条目与 `from`/`to` 的对齐。
- 回归报告正文记录结论与证据。执行阶段以 `optional_skip:Execution:` 跳过时，报告结论为 `blocked`，并说明跳过原因和缺失的验证条件。

## 常见 gate 报错对照

| 报错 | 原因 | 处理 |
|---|---|---|
| `requires artifact type: <t>` | 当前 Run State 未登记该类型 | 核对产物位置及 manifest，按恢复指南关联后重新校验 |
| `artifact still matches the untouched managed template` | 后序 phase 模板没填 | 先写内容 |
| `requires note prefix: <前缀>` | 缺该阶段 note | `record --note "<前缀> ..."` |
| `knowledge_used path does not exist` | 路径不在仓库内 | 换成 `knowledge/` 或仓库 `skills/<name>/references/` 下的真实文件 |
| `dangling_reference ... TC-00n NOT FOUND` | 提前引用未生成的用例 | 改成散文指代 |
| `unresolved placeholders` | 正文有尖括号占位 | 改成自然语言 |
| `missing template section` | 删掉了模板必备节 | 从 `templates/artifacts/` 取回节标题 |
| `requires predecessor gate passed` | 前置 phase 没 PASS | 回上一 phase 补 gate，别硬推 |
