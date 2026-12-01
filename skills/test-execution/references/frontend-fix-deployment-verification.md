# 前端修复的部署级验证（造镜像、bundle 取证、登录注入、SPA 导航、canvas 读数）

适用：修复落在前端展示层（文案、标签、列名、图表轴名、tooltip），而后端未改。这类修复常出现「分支上有、任何环境都没有」，验证顺序固定。

## 1. 先判定修复在不在，再谈验证

```bash
git -C <repo> branch -r --contains <sha>          # 只命中 origin/bugfix/* = 未合入主干
git -C <repo> merge-base --is-ancestor <sha> origin/main && echo merged || echo not-merged
git -C <repo> log -1 --format='%h %ad %s' <tag>   # 版本 tag 到底指向哪次提交
```

- 镜像 tag 常是版本名（`v2.0.x-qxcp1`）而不是短 sha；**必须解析它指向的提交**再判新旧，不能凭 tag 名字猜。一个两个月前的版本 tag 看着比修复新，实际差了整个季度。
- 两个分支平行（共同祖先是一个 feature merge）时，任何一个环境都不同时含两边，所以「A 环境有这个功能」与「A 环境有这个修复」是两件事。

## 2. 造出带修复的镜像（不动用户工作树）

```bash
WT=<scratch>/wt-<id>
git -C <repo> worktree add "$WT" <fix-branch>
cd "$WT" && docker buildx build --platform linux/amd64 \
  -t <registry>/<svc>:<short-sha> --push .
```

- 56 集群是 amd64，本机多为 arm64，**必须显式 `--platform linux/amd64`**，否则推上去起不来（exec format error）。
- `Dockerfile` 里 `FROM --platform=$BUILDPLATFORM <registry>/node:20` 的写法配 buildx 正好：构建阶段跑本机架构，产物阶段拉 amd64。
- registry 认证通常已在 `~/.docker/config.json` 的 `auths` 里现成可用；`curl .../v2/` 返回 401 是正常的（需要 token，不代表不可用）。
- 不要 `git checkout` 主工作树：它会覆盖用户未提交的 WIP。worktree 用完可留可删。

## 3. 部署与回滚（都要写进执行记录）

```bash
# 部署前先记旧 tag
kubectl -n <ns> get deploy <svc> -o jsonpath='{.spec.template.spec.containers[0].image}'
kubectl -n <ns> set image deploy/<svc> <container>=<registry>/<svc>:<short-sha>
kubectl -n <ns> rollout status deploy/<svc> --timeout=180s
# 回滚
kubectl -n <ns> set image deploy/<svc> <container>=<old-image>
```

容器名用 `-o jsonpath='{range .spec.template.spec.containers[*]}{.name}{"\n"}{end}'` 取，别想当然。

## 4. 证据取构建产物：bundle 字符串前后对照（不需要登录）

```bash
curl -s http://<host>/<base>/ -o index.html
grep -o 'src="[^"]*\.js"' index.html | head -1        # 入口 bundle
curl -s http://<host>/<base>/assets/index-XXXX.js -o before.js
for kw in <期望出现> <应当消失>; do printf '%-14s %s\n' "$kw" "$(grep -c "$kw" before.js)"; done
```

- 部署前跑一遍、部署后跑一遍，同一组关键词。**0→1 与 1→0 的计数变化就是对照证据**，比截图更硬、可复跑、无需账号。
- **入口 bundle 的文件名带 hash，每次构建都会变**（`index-BlRMkwUB.js` → `index-D_CSw6Mk.js`）：部署后必须重读 `index.html` 取新入口名再抓，沿用旧文件名会 404 或拿到缓存旧包，两边一对比就把「没变」误判成「修复没生效」。
- 压缩后 bundle 里仍能看到接线：函数被改名为短名（如 `o4e`），但字符串常量与调用点保留。用 `grep -o '.\{0,90\}<符号>(.\{0,50\}'` 抓调用上下文，能证明「轴名真的接到函数上」而不只是「字符串存在」。
- 单文件 bundle（未分 chunk）时关键词全量 grep 即可；分 chunk 的工程要先定位承载该组件的 chunk。
- **同一台主机上常并存两代前端，根路径 `/` 未必是被测应用。** 取入口 `index.html` 的三处判定：`<title>`、
  脚本形态（`app/main.*.bundle.js` + `app/polyfills.*` = Angular 老应用；`assets/index-<hash>.js` + `vite.svg`
  = Vite 新应用）、命中的词汇层级。**命中一半旧词汇（老应用里的同类图例）而关键新术语 0 命中时，先怀疑
  grep 错了应用，不要判「镜像缺该功能」** —— 部署版真实入口常在 `/<product>/` 子路径，先
  `curl -s -o /dev/null -w '%{http_code}' http://<host>/<product>/` 确认 200 再取 bundle。
- **去 pod 里 grep 静态目录，比逐个 curl chunk 快且准**：`ls /usr/share/nginx/html` 找到产品子目录，
  再 `grep -rl <中文字串> /usr/share/nginx/html/<product>` 直接定位承载文件，之后只在这一个文件上做计数。
- **穿过 ssh + kubectl exec 时用 heredoc，不要嵌套引号**：`ssh host 'kubectl exec $POD -- sh -c "grep \$F"'`
  里 `$F` 被外层吞掉，命令退化成 `ls -la` 落到容器根目录，输出一整屏 `/bin` `/etc`，看着像「文件不存在」。
  写成 `sshpass -e ssh host 'bash -s' <<'REMOTE' … REMOTE`，远端展开留在远端，一次就过。
- **文案在构建产物里常是模板拼接，整词 grep 命中 0 不等于文案不存在。** 先用词干计数
  （`grep -o 缺料 | wc -l`），再 `grep -oE '.{40}缺料.{40}'` 挖出构造语句
  （`t==="effective"?`有效${r}`:`无效${r}``），由映射表反推界面真实文案。断言必须用构造出来的那句
  （`faulted` 映射为「故障」时写「有效故障」），不要用 PRD 的同义词（「停机」）—— 否则一条本该通过的用例
  变成假失败；而这个用词差异本身要单独记成文案观察项，不要混进通过/不通过判定。

## 5. 登录：用接口换 cookie，不在表单里输密码

前端登录接口通常就是 UAA：

```python
r = httpx.post(f"{BASE}/auth/login",
               json={"username": UAA_USER, "password": UAA_PASS, "rememberMe": True})
# r.cookies -> access_token / refresh_token（HttpOnly）
```

把拿到的 cookie 通过 CDP 注入浏览器（HttpOnly 用 JS 写不了，CDP 可以）：

```python
cdp("Network.setCookie", name="access_token", value=tok,
    domain="<host>", path="/", httpOnly=True, secure=False)
goto_url(f"http://<host>/<base>/")
```

- 凭据取项目 `.env` 里的测试账号；这等价于自动化登录，**不是在登录表单里输入密码**（表单输入密码是硬禁止）。
- 先看项目自己的 UI 自动化仓有没有现成的登录 page object 与层级选择实现（比手捣稳），但**先确认它测的是同一代前端**：DevExtreme 那一代的 `.dx-list-item-content` / `.dx-treelist-*` 选择器在 Tailwind 重写的新前端上一个都匹配不到，照抄会白跑一轮；不过同一仓的 `data/default.yaml` 仍可直接借用（base_url、安装位/车间/区域的取值）。
- `access_token` 的 `Max-Age` 常只有 299 秒：注入后立刻完成导航与读数，中途失效就重新登一次再注入。
- **注入 localStorage 的 token 不被采纳时，认证走的是 httpOnly cookie**：LibreChat 系的
  SPA 登录接口返回 `{token, user}`，但前端启动只拿 `refreshToken` cookie 换会话，
  `localStorage.setItem('token', jwt)` 之后刷新仍停在登录页。此时 `curl -i` 取
  `Set-Cookie` 里的 `refreshToken`，用
  `cdp('Network.setCookie', name='refreshToken', value=..., domain=<host>, path='/', httpOnly=True)`
  注入再 `goto_url`；成败只看一个信号——页面上还有没有 `input[type=password]`。
  登录响应体里的 token 可直接丢弃，界面用不上它。
- 浏览器会话中途崩掉（CDP 报 `no close frame received or sent`）后 `ensure_real_tab()`
  常落到 `about:blank`，cookie 与 localStorage 一并丢失：重新取一次 refresh cookie 注入
  即可，不要据此判定「环境坏了」或「登录过期」。

## 6. SPA 导航：从首页深入到承载该组件的视图

以一个「树形分组 + 视图 tab」的产品为例（分组节点是自定义组件，不是路由）：

| 步骤 | 做法 |
|---|---|
| 顶部选择页 | 卡片可能是 `button` 也可能是 `div`：先用 `document.querySelectorAll('button, .card')` 数一遍，再按真实标签点；点完要确认 URL 或标题已变，没变说明还差一步确认按钮 |
| 层级选择页 | 卡片常是 `div.<node-class>`，点内部 `.node-name` 进下一层，点整行有时只展开不切换 |
| 树 | 带折叠箭头的行才可展开；层级（区域 → 产线 → 工位 → 设备组）以产品实际命名替换 |
| 视图 tab | 视图常按层级注册（如只在「设备组」层出现的「维保」视图），在父层找不到不是缺陷 |
| 跳过选择流程直接定位 | 找到状态存储（如 `localStorage['<app>-store']` 的 `state.selectedXxx`），用接口取到对象后整体替换再 reload；直接访问深层路由常 404，这是这类 SPA 的常见行为 |

坑：

- 卡片声明了类似 `h-11 cursor-pointer` 的样式但元素是 `button`；用 `div` 选择器会得到 0 个。
- 多步选择必须逐步点完（例如 区域 → 车间 → 「确定」），漏一步页面不动、URL 也不变，看起来像点击无效。
- 组件库的下拉常需要真实鼠标事件：先 `click_at_xy(元素中心)`，再读浮层里的叶子节点取文案；直接 `.click()` 只改状态不开面板。
- 组件库 Select 需要**真实鼠标事件**：先 `click_at_xy(元素中心)`，再读 `.ant-select-dropdown` 里的叶子节点取选项文案；直接 `.click()` 只改状态不开面板。

## 7. 图表读数：canvas 里没有 DOM

ECharts / Canvas 图表的坐标轴名称、图例、tooltip 全部画在像素上，`innerText` 读不到。

```python
p = capture_screenshot()
vision_analyze(image_url=p, question="读出：趋势图纵轴名称、图例文字、周期控件文案")
```

- 先看 `document.querySelectorAll('canvas').length`：**0 表示图表根本没渲染**，多半是该节点在这个时间窗内无数据，换一个有数据的节点比反复截图快。
- **`canvas.width/height` 是位图尺寸，等于 `clientWidth × devicePixelRatio`**：CSS 663×320
  在 DPR=2 的机器上读成 1326×640。断言两套都记（「CSS 663×320，位图 1326×640」），否则会把
  正常渲染当成尺寸翻倍缺陷，也会把 DPR=1 的 630×320 当成布局不对；`clientWidth` 才是与设计稿
  可比的那个数。
- 找一个有数据的对象：接口按 id 查 `articles/<id>` 拿祖先链（`installation` / `parent` 逐级），再回页面按层级点下去；或直接用产品侧已知的样本 id。
- 想让趋势图出现，常常还要再点一次「查看趋势」之类的下钻按钮，页面切到「动作维保」层。
- 截图不入库（体积与可复现性都差），把读数写进执行记录：`y_axis`、`legend`、周期控件文案、横轴刻度样例、点数。

## 8. 判定要点

- 一个「修复前形态」的对照必须在**未含修复**的部署上做（旧 bundle grep），否则无法排除「环境本来就是这样」。
- 文案类修复通过后，继续盯两件事：同名指标在其他页面/图例里是否还是旧词（跨页不一致），以及标签声称的统计量是否真是那个统计量（中位的平均 ≠ 中位）。
- **同一张图上「纵轴名 / 提示框首行 / 图例」是三处独立字符串**：改造类修复常只改前两处，图例仍是写死的旧常量。第三处不一致属**新缺陷**——记 `FINDING-###` 并单独提单，不要写成「回归失败」（主判据已通过，两件事分开报）。
- 验证完成后把「本轮用的是本地构建镜像、修复未合入主干」写进记录与报告：下次从主干重新构建部署，环境会退回修复前形态。

## 9. 对话式 agent 界面：长耗时、判活与拆分判定

问答式产品（聊天 + 工具调用 + 图表）的用例不能按「点一下看结果」的节奏执行，
一条业务问题跑 3–10 分钟是常态。

**判活，不看前端的「停止」按钮。** 前端按钮只反映 SSE 连接，连接断了按钮可能还在转，
反过来服务端已经结束而页面没刷新也常见。两个硬信号：

```bash
kubectl -n <ns> exec <pod> -- sh -c "ps -eo pid,etime,args | grep -E 'python3|timeout' | grep -v grep"
kubectl -n <ns> exec <pod> -- sh -c "grep -E 'console stream done' <app.log> | tail -3"
```

- 能看到 `timeout 900 python3 runtime_tools/xxx.py` 且 `etime` 在涨，就是在跑（模型自己写了
  临时脚本在查库），不是卡死；此时等着或按步骤里的超时阈值中止，别反复刷新页面。
- 日志出现 `console stream done: event_count=N has_response=True` 说明那一轮服务端已结束，
  页面仍显示生成中则是前端状态问题，两者要分开记。

**判定拆两段，结论分开给。** 同一个用例里先用构造数据打渲染链路，再用真实业务问题打上层能力：

| 段 | 输入 | 判据 | 失败含义 |
|---|---|---|---|
| 渲染 | 「请直接用 echart 代码块画柱状图 A=10/B=20/C=30」 | 约 20 秒内出现 canvas，柱/轴/标签齐全，无裸 JSON | 前端渲染缺陷 |
| 业务 | 真实问题（含月份、班次口径、指标，如「某年某月整月，白班和夜班分别看，产能最低的产线是哪条」） | 预期时长内给出结论或图表 | 上层能力缺陷（SOP 未加载、数据链路缺失） |

渲染通过而业务超时，是**一条用例两个结论**，写成「部分通过」并说明哪一段失败；
不能用一个失败盖掉全部，也不能拿渲染通过替业务链路背书。

**业务段失败，先证「技能到底加载了没有」，再谈模型能力。** 表现是反复 write_file 造临时脚本、
二三十次工具调用仍无结论时，查 agent 日志的 frontmatter 告警，再按字节核对文件：

```bash
kubectl -n <ns> logs <agent-pod> | grep -i "missing required fields"   # SKILL.md ... Skipping.
kubectl -n <ns> exec <agent-pod> -- sh -c 'for f in <skills-root>/*/SKILL.md; do printf "%s " "$f"; head -c 3 "$f" | xxd -p; done'
```

- `head -c 3` 输出 `efbbbf` 即 UTF-8 BOM：frontmatter 首行变成「BOM + ---」，解析器读不到
  name/description，整个 skill 被**静默跳过**（只有一条 WARNING，不影响启动）。`2d2d2d` 才正常。
- 跳过的往往正是最核心的那两个（业务分析、多数据源），其余几个照常加载，于是现象看起来像「模型变笨」
  而不是「技能没生效」。
- 拿到环境证据后回仓对撞：同一文件在 `release/*` 带 BOM、`main` 不带，就锁定为**打包分支**问题，
  不是运行时或部署问题；写进执行记录时把「日志告警 + 首字节 + 分支对照」三件一起写，才够开发定位。

**中止也是证据。** 超过步骤里写明的阈值就中止，并把「已发生的工具调用次数、最后一条命令、
前端最后一次刷新的内容长度」记进执行记录——这些是「为什么慢」的直接材料，比事后推测有用，
同时给共享环境减负。超时阈值要写进用例步骤（如 120 秒），执行人才能一致判定。
