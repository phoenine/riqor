# 多源变更分析

用于一个特性或问题跨多个仓库、多个来源时，将 PRD、禅道、GitLab MR、commit 和本地源码合并成统一需求或影响说明。

## 典型场景

- 前端 MR 与后端本地 commit 共同实现一个功能。
- 禅道 task/story 只写业务目标，实际变更散落在多个服务。
- 一个 Bug 修复同时涉及 UI、API、权限、数据处理或公共库。
- release scope 需要从多个 GitLab 项目和本地 repo 合并。
- **同一迭代的多个任务实为一条链路**：用户一次抛出多个任务（task A/B/C）
  要求验收时，先核对 execution/迭代、研发人、上下游关系——同迭代、
  同研发、后一任务的输入是前一任务的产出（如 采集→传输→处理→导出）
  时，合并为**一个特性范围**（一条 run、一个 scope 目录、一份需求规格，
  REQ 按层分段连续编号），不要拆成多个特性分别出资产；仅在任务间
  无依赖时才保持各自 scope。

## 分析顺序

1. 记录 `project_id` 和适用 `tracks`。
2. 用 Project Profile 解析远端项目与本地 product repository。
3. 按来源分别收集证据：
   - PRD/禅道：业务目标、验收标准、用户可见行为。
   - GitLab MR/commit：变更文件、描述、关联 issue/task、pipeline。
   - 本地 dev repo：真实 diff、代码路径、接口、UI、数据口径。
4. 合并成统一的功能边界、用户路径、API/数据约束和风险入口。
5. 输出 open questions，不用猜测补齐缺口。

**合并前先核对既有产物**：同目录下可能已存在各任务单独出的需求/风险
资产——引用了过期 commit、或把兄弟任务的内容写错（如引用已改名的任务）。
先 fetch 四仓刷新到远端分支 head，对照旧资产里的 commit 判断基线漂移；
旧任务描述里的 MR 链接用源码平台 API 核对状态——MR 可能仍是 opened
未合并，实现只在 MR 源分支上，不在默认分支 head 里：

```bash
# MR 状态/sha/源分支（路径需 URL 编码）
glab api "projects/<group>%2F<repo>/merge_requests/<iid>"
# 未合并 MR 的代码实读：fetch 其源分支后按 FETCH_HEAD 读
git fetch origin <source_branch>
git show FETCH_HEAD:<path> | head -50
git diff origin/<default>..FETCH_HEAD --stat
```

以 MR 源分支实读为证据基准（状态以 API 返回为准，不要只看任务是否
标 done）。旧资产作为素材吸收，纠错后写入合并版；处置（归档/删除）
按变更清单征询用户。

**判断「前序分支是否已被目标分支取代」**（任务评论说「已合入」不代表代码
层面并入）：

```bash
git merge-base --is-ancestor <旧分支head> <新分支head> || echo "未并入"
git ls-tree <新分支head> --name-only | grep -E "<旧分支改的入口文件>"
```

- `--is-ancestor` 非零 = 旧分支不在新 head 历史里。
- 旧入口文件在新分支上仍存在 ≠ 仍在被使用——继续核对新运行路径是否经过
  它们（如新包 pipeline_v2 不 import 旧入口）。
- 给出旧机制→新机制的取代映射（如 领取表 → 会话锁+覆盖幂等；注入脚本 →
  错误分类模块），结论落成验收裁决：基准以新分支 head 为准、旧分支不纳入、
  其风险由对应 US/TP 承接——写入需求的 D 表核实结论，不要留开放问题。

## 合并判断

| 来源 | 主要价值 |
|---|---|
| 需求/PRD | 业务意图和验收目标 |
| 禅道 task/story/bug | 组织上下文、模块、状态、历史行为 |
| 前端变更 | 用户入口、页面状态、交互、可观察结果 |
| 后端变更 | 权限、校验、数据口径、接口契约、状态机 |
| 公共库变更 | 跨模块回归影响 |

## 输出要求

- 需求说明必须列出所有已确认来源和未确认来源。
- 代码证据进入 `repository_evidence`。
- 多仓库结论要写清哪个 repo 支撑哪个行为。
- 下游风险和测试点不要把前后端编号混在同一个含义里；用稳定前缀或 artifact ID 保持可追溯。
