# 部署基线核验与刷新

验收环境被重新部署（「环境又更新包了」「版本对不上」）时用这份流程。目标是
先把「现在跑的是什么」钉成可复现的 tag→commit 证据，再动产物；顺序反了就会
把新包的结论写进旧 baseline 的文档里。

## 第 1 步：列全部署对象，不要只看 Deployment

`kubectl get deploy` 只给一部分答案。一个「包」往往由主镜像 + init 容器镜像 +
CronJob 镜像拼成，三者可能来自不同 tag。

```bash
kubectl -n <ns> get deploy,sts -o custom-columns=NAME:.metadata.name,IMAGE:.spec.template.spec.containers[*].image --no-headers
kubectl -n <ns> get sts <name> -o jsonpath='{range .spec.template.spec.initContainers[*]}{.name}{" image="}{.image}{"\n"}{end}'
kubectl -n <ns> get cronjob -o custom-columns=NAME:.metadata.name,SCHED:.spec.schedule,SUSPEND:.spec.suspend,IMAGE:.spec.jobTemplate.spec.template.spec.containers[0].image --no-headers
kubectl -n <ns> get pods -o custom-columns=NAME:.metadata.name,START:.status.startTime --no-headers
helm -n <ns> get manifest <release> | grep -E 'image: ' | sort -u    # 权威全集，含 init 容器与 Job
helm -n <ns> get values <release>                                   # 用户覆盖值，能看出 tag 是何时被改的
```

判断要点：

- **init 容器决定「内容」**：主镜像只提供运行时，挂进容器的业务包（bundle、
  ontology、提示词）常由 init 容器从另一个 tag 拷入后再以只读卷挂载。此时
  「部署版本」是两个 tag，取证要分开写：运行时看主镜像 tag，提示词/技能/
  算法口径看 bundle tag。
- **`/api/config` 的 `interface.buildInfo` 不能当版本来源**：生产构建常把它设成
  `false`（或返回 `None`），换包后反而更拿不到 commit。版本一律从集群对象
  （镜像 tag + `helm get manifest`）反查，不从接口读。
- **部署 chart 与本地仓库可能对不上**：`helm get manifest` 里出现的对象
  （例如某个 CronJob）在仓库 `chart/templates/` 里没有模板，说明部署用的
  chart 不是工作区这条分支能渲染出来的。这本身是一条交付风险，要写成条目，
  不要默默绕过。
- Pod 的 `startTime` 是「这一包什么时候上的」的唯一可信时间戳；用它切分哪些
  证据来自旧包、哪些来自新包。

## 第 2 步：tag → commit，并确认新旧关系

```bash
git -C <repo> fetch --tags origin        # 本地 clone 常缺新 tag
git -C <repo> ls-remote --tags origin 'v*'   # 远端 tag 清单，^{} 行是剥壳后的 commit
git -C <repo> log -1 --format='%h %ad %s' --date=short <tag>
git -C <repo> branch -r --contains <tag>  # 空结果 = 只在 tag 上，没有分支承载
git -C <repo> merge-base --is-ancestor <old-commit> <new-tag> && echo ANCESTOR || echo FORKED
```

- `merge-base --is-ancestor` 为真说明旧基线是新包的历史祖先（延续开发）；为假
  说明两条线并行，旧结论一律作废而不是「已修复」。
- 镜像 tag 若是短 sha，`git log --oneline <tag> -1` 能确认它确实存在于仓里，
  也顺带看出哪一侧更靠前。
- 一个仓可能同时供两个组件（如运行时镜像 + 业务 bundle），commit 不同就在
  `record --repository` 里用**两个 name**（`<repo>` 与 `<repo>-bundle`），同名
  upsert 会互相覆盖。

## 第 3 步：布局可能整个换掉，先验文件在部署 tag 上存在

同一仓的不同分支可能不是「同一套目录的几个提交」，而是两套布局（例如 main
上是 `agents/` + `ontology/`，release 分支上是 `agent_profile/` + `onto/`）。
旧产物里 `path:line` 全部来自哪条分支，决定它在新包上还成不成立。

```bash
git -C <repo> cat-file -e <tag>:<path> && echo EXISTS || echo MISSING
git -C <repo> ls-tree -r --name-only <tag> | grep -iE '<keyword>|<ext>'
git -C <repo> grep -n '<symbol>' <tag> -- <path>
git -C <repo> show <tag>:<Dockerfile> | grep -nE 'COPY|chown|chmod|USER'
```

**每条要沿用的代码证据都要重跑一次**：文件不在部署 tag 上就整条重写（换成部署
版真实承载该信息的文件），文件在但行号漂移就更新行号并在详情里注明「新包行号
较旧包整体后移」。不要保留一条指向不存在文件的证据。

## 第 4 步：只在运行态才看得到的事实，进容器只读探

权限位、挂载属性、打包进镜像的文档、环境变量来源，都要在 pod 内看，不能从
Dockerfile 推。

```bash
kubectl -n <ns> exec <pod> -- sh -c 'ls -ld /bundle /bundle/*; find /bundle -perm -0002 -type d | head'
kubectl -n <ns> get sts <name> -o jsonpath='{range .spec.template.spec.containers[*]}{range .volumeMounts[*]}{.mountPath}{" ro="}{.readOnly}{"\n"}{end}{end}'
kubectl -n <ns> get deploy <name> -o jsonpath='{range .spec.template.spec.containers[0].env[*]}{.name}{" secret="}{.valueFrom.secretKeyRef.name}{"\n"}{end}'
```

判读规则：

- **可写性看挂载，不看 mode 位**：目录位 `2777` 但卷 `readOnly=true` 时实际不可写；
  反过来 `2755` 且属主就是运行用户、卷可写时是**可写**的。只凭 `find -perm -0002`
  会两头判错。`test -w` 报不可写时，回查 `volumeMounts[].readOnly` 再下结论。
- 权限收口常常是「目录位 + 只读挂载」双保险，验收要两条都记，并把「挂载改可写即
  复活」写进决策备注。反向也成立：mode 位看着收紧（2755、属主是运行用户）时，真正
  拦住写入的可能是只读卷，报「已闭环」要把挂载那一半一起写进去。
- **bundle 里的技能要验「真的加载上了」，不是「文件在里面」**：运行时按 SKILL.md 的
  frontmatter 识别技能，文件头带 UTF-8 BOM 时首行不是 `---`，解析失败后整块被静默
  跳过，日志只留一行 `SKILL.md … is missing required fields (name or description).
  Skipping.`。查法：

```bash
kubectl -n <ns> logs <pod> --tail=200 | grep -i 'SKILL.md'
kubectl -n <ns> exec <pod> -- sh -c 'for f in /agent-bundle/skills/*/SKILL.md; do printf "%s " "$f"; head -c 3 "$f" | xxd -p; done'
```

  `2d2d2d` 是正常的 `---`，`efbbbf` 就是 BOM。同仓不同 tag 可能不一致（release 分支
  带 BOM、main 不带），一律按部署 tag 核。技能没加载时 agent 会绕开 SOP 反复写临时
  脚本试错，表现为「业务问答很久不给结论」——先查这一行 WARNING，再谈模型能力或数据
  链路，否则会把环境装配问题记成产品缺陷。
- 数据库类只读核实：URI 从业务 pod 的 env 取（`kubectl exec deploy/<app> -- printenv MONGO_URI`），
  再 `kubectl exec <db-pod> -- mongosh "$URI" --quiet --eval "$(cat /tmp/probe.js)"`；
  JS 先写成文件再传（见 SKILL.md 探针规则），**断言用布尔**（`startsWith("v1:")`、
  `length===71`），不要打印值——工具输出会把疑似口令的值掩码成 `***`，切片打印就
  拿不到可引用的证据。

## 第 5 步：产物横扫清单

一次换基线要改的位置（漏一处就自相矛盾）：

1. 需求规格：`适用版本` 行、来源表的环境行、`实现证据` 表（每仓一行的 commit 与
   路径）、`基线刷新记录`（old→new + 依据 + 影响）。
2. 需求规格的裁决表：基线类 Q 项（「以哪版为准」）的结论要改写；证据变了的 D 项
   （目录布局、加密形态、调度实现）逐条重述。
3. 风险分析：问题本质 / 代码证据 / 影响 / 疑点 / 验证方式 / 决策备注 六个字段
   整条按新证据重写，矩阵行与详情必须同状态同等级；状态可用的收敛值里
   `closed` 表示「已修且实测」，`pending_validation` 表示「证据不足，不敢判」。
4. 用例：断言依据里的 `path:line` 换成部署 tag 的位置；旧包结论要退成备注里的
   「只对旧基线成立，须在新包重跑」。
5. 执行记录：环境目标行、执行窗口、`环境归属说明`、旧包条目改 `superseded（旧包）`、
   新增条目写清探了什么，结论段的计数（通过/不通过/条目总数）与可追溯范围。
6. 汇总与测试点：Gate 结果行、风险条数、`ER-###` 区间、风险覆盖表新增行。

扫完再跑 `validate_artifact.py`（每个 artifact 类型）+ `validate_test_cases.py` +
`traceability_lint.py`，最后 `gate`，并按第 2 步的结论 `record --repository`
（含 `--repository-evidence`，`supports` 填本次的 artifact id）。

## 第 6 步：换基线之后不要「沿用结论」

- 旧包上判过的用例，只有**在新包重跑过**才能给新结论；把旧结论原样留在表里等于
  伪造新环境证据（用户会直接问「这是在哪台机器验的」）。
- 新包修复了旧缺陷，就把该风险置 `closed` 并写实测证据；同一轮把对应用例断言、
  执行记录条目、汇总计数一起改，别只改风险一行。
- 交付物（打包脚本、chart、release-images、部署文档）与实际部署不一致时，写成
  单独的交付风险条目，而不是在需求文档里加一句备注了事。
- **横扫没做完的信号是用户问「测试点和测试用例也更新了吗」**：这句话出现就说明
  这一步漏了，不要解释，直接补齐并回报改了哪几个编号。风险重做不是风险文件写完
  就结束，而是 TP 覆盖行、TC 断言依据与旧结论备注、ER 条目与计数全部对齐为止。

## 第 7 步：加固类修复本身会带出两条新风险

新包把某条安全缺口改成正向实现（凭据落盘加密、目录只读、权限收口）后，不要只把
旧风险置 `closed` 收工 —— 同一轮按「新引入的依赖」补两条：

1. **密钥/权限的载体生命周期**：密钥从哪来（env 还是独立 Secret）、有没有轮换流程、
   密文有没有 key 版本标识、备份是否与数据同备。找不到轮换方案就写
   `pending_validation` 而不是 `validated`。
2. **旧数据与旧现场配置的升级兼容**：新实现若是 fail-closed（读到旧形态直接报错，
   而不是回退或迁移），历史数据在升级后即不可用；去仓里找迁移脚本/一次性重加密入口，
   找不到就写「需人工重录」并把影响面写进风险。

配套动作：新风险编号从现有最大值续写（不重排），给每条配一条可执行用例（造一条
旧形态记录 / 移除密钥重启），用例备注写明属共享环境写操作、需授权后执行；不要为了
凑覆盖把新风险随便挂到既有用例上。

## 第 8 步：「这个功能真的在这一版里」——前端打进后端 jar 时怎么证

回归前要换测试镜像，先证「候选 tag 里确实有那段代码」，再证「线上真的把这个包发给了浏览器」。
只凭 tag 名与提交日期推断，很容易装上一条不含该功能的线（两条派生线共用一个仓、一个 registry）。

**0) 先核对这台机上是不是已经就是这个 tag** —— 用户说「需要更新下 image」时，缺陷被标解决之前
开发往往已经自己滚过测试环境，重复部署只会白重启（还会顺带回退同一条线上的其他修复）。
判据用 ReplicaSet 序列，不要用 Deployment 的 `status.conditions[].lastUpdateTime`：它随任何状态变化
更新，与镜像变更不等价，能读出「比修复提交还早」这种自相矛盾的时间。

```bash
kubectl -n <ns> get deploy <d> -o jsonpath='{range .spec.template.spec.containers[*]}{.name}={.image}{"\n"}{end}'
kubectl -n <ns> get rs -o custom-columns=NAME:.metadata.name,CREATED:.metadata.creationTimestamp,IMAGE:.spec.template.spec.containers[0].image --no-headers | grep <svc>
```

镜像已是修复 sha 就写「已部署、本轮无 set image 动作」，并把 rs 的 CREATED 与禅道 `resolvedDate`
对时（rs 早于 resolved = 开发自己部署的）——这条时间线本身就是要写进 change-scope 的证据。
漏了这一步，整个回归的「部署动作」都是凭空造出来的。

1. **列 tag 与构建时间**（registry 的 `/v2/<repo>/tags/list` 裸 curl 回 401，要 docker 配置里的认证）：

```bash
skopeo list-tags docker://<reg>/<repo> --tls-verify=false
skopeo inspect --tls-verify=false docker://<reg>/<repo>:<tag> --format '{{.Created}}'
```

   把 tag 逐个 inspect、按 Created 倒序，是判断「这台机跑的是哪一批包」的时间轴；镜像 Created
   与 Pod `startTime` 常差几天（构建完放着没上），两者都要记。

2. **用功能符号筛候选 tag**，不要用提交日期（rebase 会让 committed_date 与构建时间错位）：

```bash
git show <tag>:<path/to/component.ts> | grep -c '<方法名或 i18n key>'
```

3. **已获确认的部署变更**：基线核查先只读比对。确需换镜像时，先明确目标环境、影响和恢复方式，并在执行前取得确认。已确认的变更完成后，用
   `kubectl -n <ns> rollout status deploy/<d> --timeout=240s`、
   `get deploy -o custom-columns=NAME,IMAGE,READY` 和 `get pods -o wide` 回读实际状态。

4. **证镜像内含该功能（前端打包进 Spring Boot jar 时）**：容器里通常没有 `unzip` / `jar` / `python3`，
   而 jar 内静态文件是 zip 压缩的，`grep -a <symbol> /app/app.jar` **一律 0 命中** —— 不能据此判「没有」。

```bash
kubectl -n <ns> cp <ns>/<pod>:/app/app.jar /tmp/app-<tag>.jar    # 单文件、秒级
# 主机上（有 python3 即可，不装任何包）：
#   z = zipfile.ZipFile('/tmp/app-<tag>.jar')
#   for n in [x for x in z.namelist() if '/static/' in x and x.endswith('.js')]:
#       命中判据：b'<symbol>' in z.read(n)，记下条目名与次数
```

   `app.jar` 的 mtime 与该 tag 的 Created 对得上，本身就是「这台跑的是这个包」的旁证。

   **`BOOT-INF/classes/git.properties` 是这条链路里最硬的证据**：解包后直接读它
   （`git.commit.id.abbrev` / `git.branch` / `git.commit.id.describe`），比 grep 符号更权威，
   因为它同时回答「是哪个提交构建的」和「来自哪条分支」（分支名正是判断「未合入主干」的输入）。
   符号搜不到时先看它，能立刻区分「镜像不是那个提交构建的」与「我搜错了 chunk」。

5. **再证线上真的发给了浏览器**：取 `<base>/` 的 `index.html` 拿到入口 bundle 名，
   `curl -o -w '%{http_code} %{size_download}'` 拉下来对照解包结果。注意 `index.html`
   只列 `main` / `polyfills` / `global` 这些入口包，**路由页的 lazy chunk 不在里面**：
   判「镜像里有没有这个组件」要遍历解包后的 `BOOT-INF/classes/static/app/*.js` 全部 chunk，
   先用组件特征串（同一文件里既有的方法名、图例文案）定位承载组件的那一个 chunk，再在它里面找
   修复符号，并打印每个 chunk 的命中次数。只 grep `main.bundle.js` 得 0 命中就判「镜像没这个功能」
   是最常见的误判 —— 组件几乎总在带 hash 的 chunk 里。

6. **后端要不要一起换**：把前端 service 里的 URL 常量与后端 Resource 的 `@*Mapping` 逐条对齐，
   端点齐全就明说「后端不动」，并点名哪几个端点覆盖了这条用例要走的路径。

7. 收尾：回滚命令一行、`/tmp` 里拷出来的 jar 清掉、换镜像带出的回退项（同一条线上被丢掉的其他修复）
   逐条列给用户。换完镜像第一时间的结论只能写「镜像里含该实现 + 页面已加载该 chunk」，
   功能行为本身仍未验证 —— 别把「安装」写成回归结论。
