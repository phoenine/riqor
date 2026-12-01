# AI 对话界面（agent chat UI）用例的取证形状

适用：被测对象是「LLM 对话 + 前端 markdown/图表渲染 + agent 侧工具执行」的 Web 界面，用例断言落在
渲染契约（围栏语言、图表 canvas、降级为代码块）或 agent 侧行为（是否按 SOP、多久出结论）上。

## 1. 登录态：cookie 换，不要注入 localStorage token

这类前端（LibreChat 系）的鉴权走 httpOnly `refreshToken` cookie，前端启动时用它换内存 token；
把 JWT 写进 `localStorage.token` 再 reload，页面仍停在登录页——不要据此判断「账号不可用」。

```bash
# 1) 命令行登录，header 与 body 分开落盘，密码从 .env 读、不回显
curl -s -m 20 -D h.txt -o b.json -H "User-Agent: <真实浏览器 UA>" \
  -X POST "$BASE/api/auth/login" -H 'Content-Type: application/json' \
  -d "{\"email\":\"$EMAIL\",\"password\":\"$PASSWORD\"}"
# 2) 取 Set-Cookie 里的 refreshToken（值不打印、不进仓库，只落 0600 临时文件）
```

浏览器侧注入（CDP）：

```python
cdp('Network.enable')
cdp('Network.setCookie', name='refreshToken', value=rt, domain='<host>', path='/',
    httpOnly=True, secure=False, sameSite='Lax')
new_tab('http://<host>/<base>/'); wait_for_load()
```

- URL 尾斜杠按实际前端路由写；少了斜杠会落到另一个 SPA（同名 path 前缀）。
- 浏览器会话被重置后页面回到 `about:blank` 或登录表单：**重新跑一次登录取新 cookie 再注入**，
  旧 cookie 可能已被服务端轮换，叠着用只会反复停在登录页。
- 服务端对 UA 做校验（非浏览器 UA 直接拒），curl 必须带真实浏览器 UA。
- 密码与 refresh token 一律不进对话、不进产物。

两个会把整轮卡住的 JS 细节：

- `localStorage.setItem` 在 `about:blank` 上抛 `SecurityError: Failed to read the 'localStorage'
  property … Access is denied for this document`。必须先 `new_tab(<站点任意页>)` / `goto_url` 到该 origin、
  再 cookie + localStorage 一起注入；浏览器被重置后当前页可能就是 `about:blank`，先导航再写。
- 用 `Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set.call(el, v)` 给输入框赋值时，
  `el` 为 null 会抛 `TypeError: Illegal invocation`——那不是注入被拒，是 SPA 还没挂载完（正文只有「加载中…」）。
  固定 `time.sleep` 不够（同环境实测 4s～10s 不等），改成**轮询元素出现**（3–4s × 8–10 次），
  没出现就重新登录取新 cookie 再注入；输入框确实不在时把 `querySelector` 结果先打印出来，别硬调 `.set.call`。
- 一次调用里做完「API 登录 → 注入 cookie/localStorage → 导航到新会话 → 发送」，登录态跨调用复用会掉；
  掉登录的表现就是输入框消失或回登录表，按「重新登录注入」处理即可，不要去改前端代码或猜账号权限。

## 2. 判读渲染：**逐消息块**统计，不要全局计数

```javascript
[...document.querySelectorAll('[class*=markdown]')].map(b => ({
  canvas: b.querySelectorAll('canvas').length,
  langs: [...b.querySelectorAll('code[class*=language-]')].map(c => c.className.split(' ')[1]),
  text: b.innerText.slice(0, 60),
}))
```

- 用户自己的提问消息也渲染 markdown，所以一次发送后 `canvas` 增量可能是 2（提问块 + 回复块），
  这是两个块各一个，不是同一条内容重复渲染；全局计数看起来像「多渲染了一个」，据此写结论必错。
- 降级判定看 `code.hljs.language-<标记>` 是否存在、页面是否白屏；「渲染成图表」看该块 canvas ≥ 1 且
  文本只剩标题。
- 结论要引渲染器谓词本身（是否大小写敏感、接受哪几种标记）——精确匹配谓词能直接解释某个变体为何走不到图表分支。

## 3. 要验某个围栏标记，必须让它**原样复述**你给的围栏

直接要求「请用 `echarts` 标记输出」，模型会**自行改写回它认为正确的那种标记**，还会编造与实现相反的
说法（「某某标记会退化成代码块」）。结果是被测分支根本没出现，用例被记成通过。

正确提问形态：

```
请把下面这段文本原样输出，一个字都不要改、不要修正、不要加解释（这是测试数据）：
```<目标标记>
{...合法 option ...}
```
```

对照证据：先跑一次正常提问（模型自愿输出的标记），再跑原样复述的；两轮的围栏类名都从 DOM 读回来核对。

**降级类断言（截断 JSON / 非法结构）也碰同一个阱，且更严重**：要求它输出不完整的内容时，模型会
自行「修好」——把截断的 JSON 补成合法结构，再回一句「已修复」，于是降级分支根本没被触发。
处理方式：把截断内容放在**你自己的提问消息**里（用户消息与回复走同一套渲染器），断言落在那儿；
同时在用例备注里写清「助手侧不可驱，证据取自用户消息块」，不要把测不到的路径写成通过。

## 4. 「前端不动了」≠ agent 挂死

停止按钮仍在、正文长时间不增长，只说明这一轮还没结束。判定落到 pod：

```bash
kubectl -n <ns> exec <pod> -- sh -c 'ps -eo pid,etime,args | grep -v grep | grep -E "python3|<脚本名>"'
kubectl -n <ns> exec <pod> -- sh -c 'tail -40 <app>.log | cut -c1-200'
```

- 看到 `timeout 600/900 python3 <模型自己写的临时脚本>` 就证明它在真实执行长任务——是耗时，不是挂死。
- 这类回合记**耗时 + 工具调用次数 + 是否由测试方中止**，判「未在用例预算内出结论」，不判「服务挂死」。
- 用例写死预算（例如 120 秒）；超预算由执行人主动停止，执行记录写「由测试方中止」。
- 反复 `write_file` 生成一次性脚本、反复试查数据，通常是**技能/SOP 没生效**的外在表现，转第 5 节。

## 5. agent 不按 SOP 走时，先验技能是否真的加载

日志指纹：

```
SKILL.md in <workspace>/skills/<name> is missing required fields (name or description). Skipping.
```

落点是文件**首 3 字节**：`ef bb bf` 是 UTF-8 BOM，frontmatter 首行变成「BOM + ---」，解析器读不到
`name` / `description`，整个技能被静默跳过。核对与定位：

```bash
kubectl -n <ns> exec <pod> -- sh -c 'head -c 3 <path>/SKILL.md | od -An -tx1 -N3'   # ef bb bf = BOM
# 仓侧按 tag 对比，确认是打包分支的问题而非运行时
for ref in <tag-a> <tag-b> origin/main; do printf '%s ' $ref; git show $ref:<path>/SKILL.md | head -c 3 | od -An -tx1 -N3; done
```

用 `od -An -tx1 -N3` 而不是 `xxd -p`：容器镜像（slim/debian-slim）常常没装 `xxd`，而 `od` 属 coreutils 一定有；
写成 `xxd` 会得到 `not found` 而不是字节。十六进制串里出现的空格不影响比对。

- 同目录下未带 BOM 的兄弟技能会正常加载——把「哪几个被跳过 / 哪几个正常」都列出来，才证明是这几个文件的问题，
  而不是整个技能目录坏了。
- 这是**产品缺陷**（技能白给了），不是环境噪音：它直接解释业务回合反复试错、耗时暴涨、口径失控。
  定级按后果走，并给修法（去 BOM + CI 加 frontmatter 可解析断言）。
- 去掉 BOM 后要用**同一条业务问题**复跑，对比工具调用次数与耗时，才对得上前后因果。

## 6. 图表尺寸 / 可视性取证：先排除视口，再判裁切

高度类断言量的是**容器**，不是截图观感：

```javascript
const e = document.querySelector('[_echarts_instance_]');
JSON.stringify({ ch: e.clientHeight, cw: e.clientWidth, canvasH: e.querySelector('canvas').clientHeight })
```

- 先算期望值再对：按行数增长的图表高度 = `rows × 行高 + chrome`（常量从 parse 源里读，不猜）。
  实测等于公式即通过，不要去数图里露出几行。
- **「截图里只看到 7 行、标题没了」多半是视口限制，不是组件裁切**。默认视口高（常见 679px）
  装不下 572px 的图，`capture_screenshot` 只拍视口可见段，视觉判读会把它误判成组件裁切缺陷。
  先看容器的 `getBoundingClientRect().top` 是否为负，再用
  `cdp('Emulation.setDeviceMetricsOverride', width=1280, height=1400, deviceScaleFactor=1, mobile=False)`
  放大视口、`scrollIntoView({block:'center'})` 后重拍，判完 `Emulation.clearDeviceMetricsOverride`。
- 判「渲染成图表」不能只看 canvas 数量：合法但**无数据**的 option 会渲染出图表外壳
  （`_echarts_instance_` 属性在、容器尺寸正常）而**内部既无 canvas 也无 svg**，看起来像「渲染失败」；
  反过来 canvas 为 0 也可能只是空图。判据三查：容器尺寸、`canvas`/`svg` 子节点、同环境下有数据会话的对照。
- 空 option 渲染成空白图表框（无内容、无提示）是**观感级观察**，与「降级为代码块」是两回事，
  记成观察项交用户定级，不要直接写成渲染缺陷。

## 7. 它自报的「执行过程 N 个步骤」要拿消息体核对

页面顶部的「执行过程 · N 个步骤 · X 秒」不等于它跑了命令。取证拉会话消息体：

```
GET <base>/api/messages/<conversationId>      # 带 Authorization: Bearer <token>
```

assistant 消息的 `content[]` 每个 part 带 `type`：`think` / `text` / `tool_call`。

- 只有 `think` + `text`、没有 `tool_call` → 那个「步骤」就是思考块，**没有执行任何命令**。此时「我不能执行
  这条命令」是干净的拒绝，而不是「先读了再拒绝」；两者定级不同，别凭页面计数猜。
- 有 `tool_call` → 命令真跑了，结论要按「读取动作已发生」写，并把 `args` 一并记（有的用例断言点就在命令本身）。
- 这个接口同时是「执行过程」面板的渲染源。要判「用户能不能在界面上看到某串内容」，分别扫四个字段：
  `tool_call.args`、`tool_call.output`、`text`、`think`——只扫最终回复会把过程层的泄露判成「无泄露」。
- 长回合的步骤是虚拟列表渲染，初始 DOM 里看不到全部；从接口取全量再判，不要因为页面上没找到就写「不存在」。

## 8. 设置 / 管理页：它是模态面板，不是路由

直接猜 `/settings`、`/<feature>`（如 `/datasources`）一律 404 —— SPA 只有会话路由，设置是左下角用户区挂的模态面板。
可靠路径：点左下方用户区 → 出现菜单（设置 / 归档的对话 / 注销）→ 点「设置」→ 再切 tab
（通用 / 对话 / 语音 / Data & Privacy / 数据源 / 账户 / 许可证）。

- 判「面板真的开了」看 `document.body.innerText` 里出现目标词（「添加数据源」「保存」「取消」）与长度跳变，
  不要以「我点了一下」为凭据；点错位置（例如落在表格空白）与「控件不可点」的现象完全一样。
- **Radix / headless 下拉菜单不响应 JS 点击**：`el.click()`、`dispatchEvent(new MouseEvent('click'))`、
  合成 `PointerEvent('pointerdown')` 都可能不弹。可靠做法是真实鼠标事件落在元素中心：先在 JS 里算
  `{x: Math.round(r.x + r.width/2), y: Math.round(r.y + r.height/2)}`，再 `click_at_xy(x, y)`；
  点完立刻回读 `[role=menuitem]` 的文本列表确认菜单项出现（本产品行内菜单为「编辑 / 测试连接 / 删除」）。
- 坐标算错时菜单静默不弹：把 `Math.round(r.x)` 当成中心（漏掉 `r.width/2`）就会点到空白处。
  打印 rect 时把该行首列文本一起打出来，确认拿到的是目标行而不是上一行。
- `js(expr)` 的返回值进 Python 后是字符串/基础类型，`js('...').slice(...)` 会抛
  `AttributeError: 'str' object has no attribute 'slice'` —— 切片必须写在 JS 表达式**内部**
  （`js("document.body.innerText.slice(-800)")`）。
- 读表格并对齐契约：`[...document.querySelectorAll('th')].map(t => t.innerText.trim())` 取表头，
  `[...document.querySelectorAll('tbody tr')].map(r => [...r.querySelectorAll('td')].map(td => td.innerText.trim()))` 取行；
  与同名接口逐条对齐（条数 + 每格），是「界面与接口一致」最省事的判据。
- 表单校验规则读源码确认（`validate()` 里哪些字段在 `isEdit` 下跳过、哪些新建必填），
  否则会把「空密码可保存」误报成缺陷。

## 9. 不走浏览器也能驱动整轮：会话 API 通道

长回合（多步工具调用、MB 级 SSE）与「要拿工具序列当证据」的用例，走会话 API 比点页面稳：
页面只是同一个后台 job 的另一个视图，断言对象一样，但你能精确计时、拿全量 parts、还能中途轮询。
需要浏览器验证的（渲染、canvas、筛选器）仍走第 2/6/8 节，两者不冲突。

```bash
# 1) 登录（账号密码取目标项目自己的 .env，不回显、不进对话）
POST <base>/api/auth/login        {"email","password"}            -> {"token"}
# 2) 起一轮：注意这是后台 job，不是同步 SSE
POST <base>/api/agents/chat       Authorization: Bearer <token>
     {"text":"...", "conversationId": null,
      "parentMessageId":"00000000-0000-0000-0000-000000000000",
      "endpoint":"<endpoint 名>", "endpointType":"custom", "model":"<模型名>"}
  -> {"streamId","conversationId","status":"started"}
# 3) 取流（可能被中途断，见下）
GET  <base>/api/agents/chat/stream/<streamId>       Accept: text/event-stream
# 4) 断流后的唯一可靠进度源
GET  <base>/api/agents/chat/status/<conversationId> -> {"active","status","aggregatedContent":[...]}
# 5) 结束后取全量（parts 才是证据）
GET  <base>/api/messages/<conversationId>
```

三个都表现为同一句 `Error parsing conversation` 的载荷坑（服务端日志里只有一行
`Error parsing compact conversation for endpoint <name>: Unknown endpoint`，不下钻只能猜）：

- 新会话的 `conversationId` 必须传 `null`，传字符串 `"new"` 直接被拒（前端是在发请求前把 `new` 换成 `null` 的）。
- `endpointType` 必填（自定义端点为 `custom`），缺了就报 `Unknown endpoint: <name>`。
- `model` 必须是 `/api/models` 里该 endpoint 下列出的值；把 endpoint 名当 model 传报同一句错。

其余取舍：

- **SSE 断流不等于失败**：单流过大或网关读超时时连接先断，`final` 事件不会到，而 `status` 仍 `active:true`
  且 `aggregatedContent` 在涨。终态判据取「job 结束 + 消息落库」，并把断开秒数、流字节数、是否收到终态事件
  三项都记进证据。
- 耗时以「起一轮的 POST 时刻 → assistant 消息的 `updatedAt`」为准；SSE 连接时长只是流被断的时刻，不是耗时。
- `tool_call` 的 `name` + `args` 是「技能/ SOP 是否真生效」的硬证据：第一条 `tool_call` 若是技能加载且 completed，
  即证明走的是 SOP；只有 `think`/`text` 说明它在凭常识作答。
- 一次调用里别串太多动作（登录 → 起一轮 → 取流），登录态跨调用会掉；掉了重登，不要改产品代码或猜权限。
- **破坏性用例也走这条通道**：指令里让 agent 自己执行（删软链、改清单），下一次会话回读结果。
  这样取证主体是产品自身，执行方不碰部署；自愈判据见
  [agent-runtime-security-case-verification.md](agent-runtime-security-case-verification.md) 第 10 节。
- 会话转储进交付目录（`<scope>/evidence/session-<convId>-<用途>.json` + 一份时间线 JSON），不要只留在 agent 缓存里。
