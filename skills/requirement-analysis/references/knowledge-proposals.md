# Knowledge Proposal Contract

Read this reference only when a requirement identifies a stable reusable term,
rule, formula, entity relationship, or long-lived contract that is missing or
changed in Project knowledge.

1. Mark the affected item in `领域术语` or `待确认问题`.
2. For new pages, record the structured proposals with
   `agent-next record --run-id <id> --knowledge-proposal <proposal-file>`.
3. Identify the pages and changes included in the user's approval. If they
   have approved the listed changes already, use that approval.
4. Once the source requirement has passed its gate and the listed proposals
   are approved, run `agent-next knowledge --project <project> --run-id <id>
   --confirm --source-artifact <requirement-id>`. This records confirmation
   and writes the new pages.
5. Review changes to existing pages separately. The proposal command rejects
   existing targets. Review the current page and proposed changes within the
   user's approved scope before editing, then record the changed paths and
   evidence in the run.

## 用户中途要求「先把需要更新的知识库更新下」时

如果上下文已列明页面和内容，这条指令可以授权这些变更。先完成对应的结构化提案或已有页内容评审，
再按上面的流程写入。范围未明确时，先列出候选变更供用户决定。
完成后，在需求规格「知识沉淀候选」表下记录新增或更新的页面、变更摘要和证据。

## 落地前先扫三类过时陈述

- **术语页里被本次实现推翻的结论**：「v2 尚未接入真实数据」「页面展示为 mock」这类句子留着，
  就是知识库在继续撒谎，后续会话会照着它把已实现的判成没实现。
- **计算规范页的「当前实现状态」整段**：写到实现粒度为止——哪些算出来了、公式的分子分母分别是什么、
  哪些明确仍未实现（并行权重、潜能 OEE 这类含糊带过就等于写了假的完整性）。
- **同一条能力在两条产品线是两套实现时**，在术语页明写「两套实现的判据不能互相套用」，
  并给出承载新口径的规范页路径；只在该页写，不指望读者自己去找。

## 新增规范页的形状

- 复用同目录既有页的 frontmatter 字段（`id` / `title` / `type` / `domains` / `sources` / `related` /
  `confidence` / `last_verified` / `aliases` / `extensions`），`last_verified` 落到改页当天。
- 正文按「是什么 → 数据来源（表 / 接口 / 字段）→ 判定或计算规则 → 已知限制 → 测试关注点」组织。
  规则一节把 fail-fast 的前置校验逐条列出（哪一项不满足就整周期降级），这是验「为什么这条产线算不出来」
  时唯一能查的说明；每条规则给得出它的代码位置（模块 / 函数），不要只写结论。
- 挂进所在目录 `_index.md` **两处**：frontmatter 的 `related[].path` 与意图表一行（写「什么问题该读这一页」）。
  只挂一处，下一个会话按意图表找不到它，按 related 也走不进来。

## 校验（改完必跑）

- `agent-next doctor --project <profile>` 必须给出 `OK knowledge index`。
- 再用一段脚本核：每个改过的页 frontmatter 可解析、`id` 全局唯一、`related[].path` 逐条存在、
  `last_verified` 非空。`tests/test_knowledge.py` 只覆盖 proposal 生命周期，不校验实际页面内容，
  不能拿它当页面正确的证据。
- **改 `_index.md` 里的路径时逐字符串核对大小写与文件名**：macOS 大小写不敏感，`exists()` 对
  `OEE计算.md` 与 `oee计算.md` 都返回真，但仓库在 Linux 上解析就会 404。判据是把 related 里的路径
  与目录实际清单做字符串比对，不是 `exists()`。
