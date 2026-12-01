# 源码验证检查点

用于把需求、Bug 或版本范围中的说法落到源码证据，避免只按文档或表象设计测试点。

## 基本原则

- 需求描述是意图，源码和运行证据才是实现事实。
- 不要只读前端；字段、权限、状态、计算口径常由后端服务决定。
- 不要只读 TypeScript/Java 逻辑；UI 可见性、表头、交互入口可能在模板或配置文件中。
- 字段名、i18n 文案、接口 DTO、数据库列之间要建立映射，不要直接用代码变量写测试标题。

## 必查证据

| 场景 | 检查点 |
|---|---|
| UI 行为 | 页面组件、模板、路由、权限入口、i18n 文案 |
| API 行为 | request 封装、业务 API 模块、调用点、method、query/body、响应 envelope |
| 数据口径 | DTO、实体、数据库字段、计算服务、单位/精度/默认值 |
| 状态缓存 | store、cache key、持久化、上下文切换、退出/刷新清理 |
| 跨仓库链路 | 前端调用点、网关、后端服务、公共库、数据处理服务 |

## 风险输出要求

- 每个风险要引用需求 ID、Bug ID、源码文件、commit/diff 或知识库依据之一。
- 记录 `repository_evidence`，包括 repo、文件/commit/symbol、支撑的结论。
- 对无法从源码确认的内容写为 open question 或 coverage gap，不编造。
- 测试点应覆盖业务风险、兼容性、边界、权限、数据一致性和回归影响，不只写 happy path。
- 跨语言一致性风险（两侧必须读同一协议向量才能互相兼容）的取证对象是两侧共读的向量文件本身，并逐项核对两侧实现；只读单侧无法证明一致。

## 跨仓库 / 跨分支取证

当一个特性横跨多个仓库（例如 Java Writer + Python Processor + 网关各一仓库）时，按仓库并行拆子代理取证，比单线程逐文件读更快，也不污染主上下文：

- 每个子代理只读一个仓库、限定一个 rev；任务里必须给全仓库绝对路径、rev、可用命令与待查主题清单。
- 要求每条证据给出 (仓库, 文件路径, 精确符号或行号, 逐字代码片段, 支撑结论)；未命中一律写 NOT FOUND，禁止编造行号或符号。
- 对「改造是否已合入验收基准分支」这类问题，要显式核对 rev 上该文件是否存在，而不是从需求文档的基线 commit 反推。
- 汇总结果可能被截断（head+tail 折叠并在中间省略）：汇总落盘后必须从落盘文件补齐被裁掉的条目，不要凭截断内容下结论。

读取本地未检出的分支代码用 rev 直读（`git show <rev>:<path>` / `git grep -n '<pat>' <rev> -- <path>`），不要 checkout Profile 仓库分支——命令与依据见 `agent-next` 的对应 pitfall。

## 问题单未挂 MR/commit 时如何定位修复来源

Bug 的 `repo=0, mr=0`、`linkMRTitles` 为空**不等于没有代码修复**，只是没走链接。按序取：

1. **先读 Bug 的 `actions`**：`resolved` 动作的 `comment` 往往一句话写明改了哪个接口/文件。
   CLI 的展开字段不含 actions，取法见 `zentao-sync` 的 `references/zentao-v1-data-model.md`。
2. **本地 product 仓库常落后于修复时点**（clone 的 last commit 早于 `resolvedDate`）。
   先 `git fetch --all`，再按**日期 + 路径**在**所有 ref** 上搜：
   `git log --all --since=<resolvedDate 前若干天> -- <疑似路径>`。`--all` 是必须的——
   只看当前分支会漏掉修复所在的功能分支。
3. **确认落在哪个分支**：`git merge-base --is-ancestor <sha> origin/main` 与
   `git branch -a --contains <sha>`。修复**只在 feature 分支、尚未合入主干**是常见结果，
   这是回归环境的硬约束（验收环境必须含该分支/构建），要在变更范围里写明。
4. **提交常混入无关改动**：逐条核对提交信息与 diff，把与本 Bug 无关的行为变更单列；
   其处置（找相邻问题单判定是否预期变更、找不到就按疑似回归记录）见 `bug-regression-rules.md`。

## 常见陷阱

- 把 UI 可见 bug 误判为纯前端问题。
- 把编译期类型、框架绑定、guard clause 写成手工测试点。
- 只验证原 bug 是否修复，漏掉共享组件、相邻功能和历史缺陷回归。
- 用内部字段名作为测试标题，导致测试人员无法执行。
