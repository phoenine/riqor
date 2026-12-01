# Bug Regression — Regression Report

| | |
|---|---|
| **目标** | 汇总结论与后续动作 |
| **输入** | Plan、执行记录（或执行阶段显式跳过的说明）、覆盖与影响分析 |
| **产出** | `regression_report`；通过/阻塞/失败判定；跟进项 |

**Skills:** `reporting`; Project Profile integration Skill when updating an external platform (confirmation).

**Decision values:** `passed` | `blocked` | `failed` | `accepted_with_known_issues`

When the execution phase was closed with `optional_skip:Execution:`, the report
conclusion is `blocked` and the 执行结果 section names that skip note and the
missing prerequisite; it must not describe results that were never executed.

**Machine:** artifact `regression_report`; traceability — `tools/stage_gate.py`

**Prev:** Execution
