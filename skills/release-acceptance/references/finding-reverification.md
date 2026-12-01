# Finding 复验（在指定环境逐条验证既有 finding）

触发：用户说「验证 finding」「在这个环境再验一遍」「一条一条看」「定处置」。
产物：判定 + 证据 + 处置，写回 finding 文件与状态表；**不自动提外部单**。

## 0. 先钉环境基线（最容易翻车的一步）

- 受测镜像/版本一天内可能滚动多次：开测前记录 **镜像 tag + pod startTime + 关键 env**，
  每条结论都标「环境 / 传输 / 版本」。跨版本不要把结论混着写。
- 传输形态决定结论能不能迁移：cloud=gRPC、on-prem=remoting，是**两套适配器**，
  一侧通过不代表另一侧；反之亦然。凡是位点、确认超时、重试分类、park、`close()` 的结论都要两边各验。
- 环境在你验证过程中被升级/重滚时，第一次注入可能被打断：发现 pod startTime 晚于注入时刻就重做，
  并在记录里写明「首轮被打断、已在新版本重做」。

## 1. 判定口径

- 有证据表明不成立、不适用、已解或已修复时，记录对应的关闭理由和适用环境。
- 未复现、未触发或未证的条目保留为待验证，注明已覆盖的条件和剩余缺口。
- 「成立且未修」的条目单列处置：建议立项 / 技术债 / 观察项 / 部署检查项。
- 每条必须带：判定 + 关键数字 + 取法（命令 / SQL）。不要写「已验」「无问题」这类空话。
- 需要构造才能发生的，**不要写「不成立」，写「未复现（需构造）」**；构造不出来就写「未证」，
  并说明原因（缺标签/缺数据），绝不拿代码推断冒充实测。

## 2. 按 finding 的性质分别处理

| 性质 | 怎么判 | 写法 |
|---|---|---|
| 环境形态类（端口、ACL、外部组件） | 证明当前形态下不可能出现，并指明它属于哪种形态 | 「不适用（remoting 下无 8080/8081 端口对）」 |
| 前置条件类（上下游不闭环、源表空） | 证明前置条件已恢复（行数、offset、events 在动），指出因果链断点 | 「不成立 — 已解：<根因>恢复后 <指标> 正常」 |
| 未观察类（生产 0 次） | 统计窗口内触发数 = 0，同时给出触发条件 | 「未复现（需构造）」 |
| 代码事实类（技术债） | 读部署镜像内代码确认，运行态 0 触发也要写 | 「成立（技术债，运行态 0 触发）」 |

## 3. 主动构造手法（均在容器/测试资产上做过，可复用）

**先看有没有更便宜的等价量化**：能用测量替代造数据的，就不要往正式库写探针。
优先使用隔离环境。需要在共享环境执行或改动数据时，先确认目标、影响和恢复步骤，并在执行前取得明确授权。

- **估算成本量化**（不造合成 cycle）：直接 `EXPLAIN ANALYZE` 复刻代码里的估算 SQL
  （`assetuid`+`plcuid`+谓词+`(epoch,ucounter)` 区间+`LIMIT`），得到**每窗口 ms**；
  阈值压力 = `probe_budget_ms` / 单窗耗时，再与真实「批均行数 ÷ 行/cycle」比对，判断是否触发。
- **DB 故障分类**：`pg_terminate_backend` 掐当前角色的 active backend
  （`application_name` 形如 `pipeline_v2_state` / `pipeline_v2_segmenter`，连接是按任务短连，需要快速轮询抓）；
  观察 `errors_total{reason}` 与 `retries_total{reason,tier}` 是否 1:1、有没有被误记成 `WORKER_FAILURE`。
- **Writer「无分区」确定性失败**：先投一条超保留窗的旧消息会被过期过滤挡掉（打不到分区缺失）；
  正确做法是 **DROP 一个未来空分区**（partman 5 分钟内会补回），再投 `ts` 落在该窗口的网关报文；
  观察 `no partition of relation` + `batch retained for retry` 退避翻倍；补回分区后应自愈。
- **MC 早放行 / TERMINATED**：给测试资产建 `dwmap`（`CYCLENUMBER/STOP`）→ 插 STOP_A 投
  `asset.data_ready` 触发 `empty bootstrap` → 插 STOP_B（区间内**不放任何其它事实**，PLC 流
  distinct ucounter == span）→ 再投通知 → 读 `metadata._pipeline_v2.coverage`。
  验证「是否可恢复」：回拨 `dispatch_cursor` 到下界 + `dispatch_version+1` + 重投同一通知。

**通知信封（`asset.data_ready`）构造要点**

```json
{"contract_version":1,"type":"asset.data_ready",
 "message_id":"<stable_id('notification',config_id,asset,plc,epoch,counter)>",
 "notification_id":"<同上>","assetuid":"…","plcuid":"…",
 "source_high":["PLC:…","<epoch>","<counter>"],"config_id":"<任意一致值>",
 "source_dwdatetime":"2026-01-01T00:00:00.000000Z"}
```

- 时间必须是**六位小数 UTC**：用部署镜像内的 `pipeline_v2.contracts.messages.time_text`，
  否则收端报 `expected UTC timestamp with six fractional digits`（消息会进 MESSAGE_INVALID 分支）。
- `message_id` 必须等于 `stable_id("notification", config_id, assetuid, plcuid, epoch, counter)`，否则 `invalid notification identity`。
- 往 `tagsrc_partitioned` 这类事实表插数据要补齐 NOT NULL 列：`dwkey,dwbit,dwdatetime,assetuid,groupuid,taguid,tagtype,tagmode,description,dwvalue,statproc,lastupdate,plcuid,plcdatetime,plcbcd1,plcbcd2,ucounter,edcuid,statproc2`（`dwbit` 是 integer；缺 `plcuid` 会直接 not-null 违规）。
- 选 ucounter 窗口要**验证 distinct=span**（PLC 流在最近数据里可能稀疏，取靠近 max 的位置常常凑不齐，要往前找连续区间）。

**注入纪律**：每个注入都成对写「清理段」，结束时核对：探针行 0、`dwmap` 0、进度行归零、全库计数与注入前一致。
合成事实尽量选**不会成为 dispatch 边界**的类型（如 `GROUPNSTOP/STOP`），避免污染游标。

## 4. 写回位置（三处，缺一不可）

1. `findings/FINDING-XXX-*.md`：头部状态块（本环境判定 + 处置）+ 本轮复验小节（时间 / 版本 / 证据数字）。
2. `findings/FINDINGS-STATUS.md`：一行看全量（`# | 标题 | 结论 | 处置 | 链接`）+ 按处置分组汇总；
   处置列使用非问题 / 建议立项 / 技术债 / 观察项 / 部署检查项 / 待验证。待注入属于待验证，需标出前置条件。
3. `findings/FINDINGS-REVERIFY-<env>-<date>.md`：逐条判定矩阵 + 本轮补测 + 环境基线表。

逐条对照复验矩阵更新状态。仅对已有结论证据的条目标注「已验」，并附版本、时间和证据位置。

## 5. 提单：只写草稿，不自动提交

- 用户明确要求：**不要自动往禅道/外部系统建单或评论**。写 `findings/zentao-XXX-draft.md` 由他决定。
- 草稿固定结构：**到底什么问题（触发链一句话 + 收敛后的 2~3 个问题点）→ 怎么复现（可直接照跑的命令/SQL + 判据）
  → 期望 vs 实际 → 影响面（含生产触发率）→ 建议修法 → 定级 → 未证项**。
- **缺陷点要收敛**：把「设计上正确的 fail-closed 行为」与「真正该修的可观测性 / 恢复路径」分开写，
  否则开发会以「设计如此」驳回整单。
- 触发是构造出来的，要在单里说明「等价于哪种现实场景」+ 生产触发率（如「60 分钟内 0 次」），避免夸大；
  重放实验（回拨游标重投）是证明「不可恢复」的最有力证据，务必附上。
- 未证到的部分单列一节「本轮未证 / 已知限制」，不要藏在正文里。

## 6. 不要

- 不要在没读部署镜像内代码前，用本地仓库代码当部署事实（版本可能不同 tag）。
- 不要用「另一套环境验过」代替本环境结论。
- 不要把「未复现」写成「不成立」。
- 不要在环境正在滚动时下结论；也不要为了赶进度跳过清理段。
