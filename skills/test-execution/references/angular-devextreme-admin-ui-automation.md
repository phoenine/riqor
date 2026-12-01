# Angular + DevExtreme 管理页的界面用例执行（复用框架、选择器、虚拟滚动、数据还原）

适用：被测页面是 v1 Angular 管理端（`/auto-model`、模型管理、消息映射、安装位这类
`app/entities/administration/*` 页面），表格是 DevExtreme `dx-data-grid`，弹窗是
`devextreme/ui/dialog` 或 `dx-popup`。

## 1. 先复用项目 UI 自动化仓，不要自写登录

顺序固定：列分支 → 确认有页面对象 → **在原文件上补一组方法** → 用例放进该业务故事目录。

```bash
# 页面对象常只在另一条分支上（并行特性分支）：先看它在不在、内容是什么
git -C <webtest-repo> ls-tree -r --name-only <other-branch> -- pages cases | grep -i <页面名>
git -C <webtest-repo> show <other-branch>:pages/admin/<page>.py | head -60   # 只读内容，不落盘覆盖
```

- 框架里通常已经有：`models/config.py` 从 `.env` 读 `WEBTEST_BASE_URL/USERNAME/PASSWORD`、
  session 级 `auth_state`（登录 + 选车间并存 storage_state）、`logged_in_page`。**不要重写这些**。
- v1 Angular 管理页往往不能复用 v2 的 `logged_in_page`，但同一仓有先例做法：
  自建 context + 让页面对象自己 `login()`，fixture 里只做 `login().open()` → `select_installation()`。
  照抄那个 fixture 形状即可。
- **扩框架是真交付，旁挂脚手架不是**。新增能力写在 `pages/<...>/<page>.py` 里单独一节方法组
  （沿用文件自己的命名与分区注释，旧方法一行不动，兄弟套件继续用）；用例写在既有故事目录
  `cases/<NN>-<story>/`，沿用 `test_s<NN>_<topic>.py` 与 `test_tc###_<behaviour>` 命名、
  allure 三件套、模块级文案常量、`tmp_path` 造数据。**不要**开 `local-<bug>/` 这类旁挂目录
  （自带 conftest + 页面对象子类 + helpers）：那里的绿灯不证明团队真正跑的那套套件，用户会当场否掉，
  并要求搬回框架——搬的时候旧方法要改成「委托」新实现，用例调用点不动。
- 页面选择器只对旧版页面成立时（自定义表格被换成 DevExtreme 表格），同样在框架文件里加新方法组，
  并把旧方法改成委托（`alias_row_count()` / `alias_values()` → 新实现），不要为了兼容去改用例调用点。
- 动手前 `git rev-parse --abbrev-ref HEAD` 确认在当前产品线分支；提交只 add 这次动的文件，
  push 前把整个故事目录跑一遍（见第 2 节）。

## 2. 跑起来

```bash
cd <webtest-repo>
WEBTEST_AM_INSTALLATION=<基地名> .venv/bin/python -m pytest cases/<NN>-<story> -q --no-header \
  -p no:cacheprovider --browser-channel chrome --junitxml=artifacts/<run>.xml
```

- **跑的是整个故事目录，不是新加的那个文件**：页面对象是共享的，加方法组/改选择器会连带影响同目录的
  兄弟套件，用户的验收口径是「先完整跑一遍 case，没有问题再 push」。兄弟套件红了也要先分组、
  再引失败断言里的旧选择器名证明归属，不要一句「跟我无关」就推掉。

- `--browser-channel chrome` 用系统 Chrome，避开 `ms-playwright` 没有浏览器缓存时报
  `Executable doesn't exist … chromium_headless_shell`；写死 headless_shell 的脚本改这一处就够，
  不要去改框架。
- 目标套件超过 3 分钟时后台跑（`> log 2>&1`），别让前台超时把已跑的证据一起丢掉。
- 先跑一条 smoke 再铺全量：确认页面对象的 `wait_ready` / `select_installation` 在新页面上仍成立。

## 3. DevExtreme 管理页选择器

| 对象 | 取法 | 注意 |
|---|---|---|
| 数据行 | `dx-data-grid.<gridCls> .dx-data-row` | 虚拟滚动只渲染可见行（2000 行时 DOM 常见 40 行） |
| 单元格输入 | 行内 `td[aria-colindex="N"] input`，填完 `Tab` 提交 | 列序：1 选择列、2 行号、3/4/5 业务列、6 操作列 |
| 行复选框 | 行 `hover()` 后点 `.dx-select-checkbox`（`force=True`） | 未 hover 时带 `dx-state-invisible`，直接点会等不到可见 |
| 表头全选 | `.dx-header-row .dx-select-checkbox` | 全选选中**全部数据行**，DOM 仍只渲染可见行 |
| 工具栏计数 | 按钮文案 `批量删除 (N)` / `inner_text` | N 来自全量选中键，是最可靠的规模判据 |
| 确认框 | `.dx-dialog .dx-dialog-message` / `.dx-toolbar-label` / `.dx-dialog-button .dx-button-text` | 按钮文案是 **是 / 否**（DevExtreme 默认本地化），不是「确定/取消」 |
| 自定义弹窗 | `.dx-overlay-wrapper.<组件类名>`，内容在内部 DOM 模板里 | 宿主 `dx-popup` 标签本身是空壳，`innerText` 读不到东西 |
| toast | `.dx-toast-message`，`wait_toast('包含文本')` | toast 只显示 2.5–3 秒 |

**判「点保存没反应」前先排掉 toast 过期**：`save()` 内部等 1.5s、调用方再等 2.5s 才读 toast 时，
错误提示（2500ms）已经消失，会得出「静默失败」的错误结论。做法是交互前挂一个 MutationObserver
（页面对象里的 `watch_toasts()` / `watched_toasts()`：把出现的 `.dx-toast-message` 等都记进 window 数组），
交互后取并集断言，而不是赌「现在还在屏上」；同时用接口或刷新后的数据确认数据是否真的没变。

## 4. 虚拟滚动下怎么断言「条数」

- **总行数取内层表格容器的 `aria-rowcount`**：
  `document.querySelector('dx-data-grid.<gridCls> .dx-datagrid').getAttribute('aria-rowcount')`
  （实测 100 行 → `"100"`、空表 → `"0"`）。有了它 `row_count()` 可以照常用，既有用例不必改成
  「只看 toast 条数」；`document.querySelectorAll('.dx-data-row').length` 只反映渲染窗口
  （100 行与 2000 行都约 40），**永远不能当总行数**。
- 交叉验证信号保留三个：操作后的 toast 文案（「已导入 2000 条别名规则」）、工具栏计数
  （「批量删除 (2000)」）、删除/清空后的 `row_count() == 0`。
- `rows.last` 是**渲染窗口的末行**，不是最后一条记录：要碰末行先
  `document.querySelector('… .dx-scrollable-container').scrollTop = scrollHeight` 等一帧，
  再取 `.last`，并用它的行号 `== 总行数` 钉住它真是末尾。
- 小规模（≤10 行）逐行读值对列序；长表上 `all_inner_texts` 会退化，一次 `evaluate` 取全表更快。

## 5. 数据准备与还原（共享环境）

- 优先用**页面自身**做数据准备与还原（批量删除 → 确认「是」→ 保存 → 等`保存成功`），
  一是走的是用户真实通路，二是界面套件不必为了对账把 admin token / 配置接口引进来。
- **清理量超过一个渲染窗口时，不要逐行勾选。** 逐行遍历 `.dx-data-row` 只走到渲染窗口（约 40 行），
  「清空表格」会剩下一截且不报错（实测 100 行只删掉 40、静默留 60）；正确做法是点表头全选**一次**
  （它是 toggle，点两次会变成全不选），再用按钮文案 `批量删除 (N)` / 确认框 `删除选中的 N 条`
  核对 N 等于 `aria-rowcount` 的真总数，执行完用 `aria-rowcount == 0` 确认清干净。
  逐行勾选只在总数就在一个窗口内时成立。探针/临时脚本的收尾同样受限：收尾后一律回读总数，
  不要用 `.dx-data-row` 的条数当「已清空」。
- 只有数据量让界面准备不可行时（上千行）才用接口 seed/还原：UAA password grant 拿 token →
  `GET/PUT /services/administration/api/<资源>/config`。PUT 前必须做 DTO→实体映射（见 SKILL.md
  「回放写请求前，先分清读端点返回的是 DTO 还是实体」）；在交付说明里写清哪一步走了接口、为什么。
- 每条用例一个 `autouse` fixture：开始 `api_clear_alias()` + `reload_page()`，结束再清空；
  断言「基线为空」放在用例第一行——上一条没还原会立刻暴露，而不是被算进本条。
- 记录执行前后真实终态（GET 读回 enabled / 规则条数 / 任何为跑通而必须先改的配置）写进执行记录；
  为跑通而先做的一次配置变更要单列成「残留变化」，不能只说「已还原」。

## 6. 页面自身的前置配置会挡住业务数据保存

管理页常有「先配置 X 才能保存业务数据」的硬前置（如 Auto Model 必须先做一次**变体长度正式变更**，
否则别名保存被前端校验拦下、接口根本没被调用）。做法：

- 执行前读一次页面上的当前值（`.auto-model-variant-length__value` 之类），为 0/空就先走正式变更流程
  （打开变更弹窗 → 选下拉值 → 勾 `.auto-model-variant-length-dialog__confirm` 的 label → 点「确认提交变更」）
  → 再开始用例。
- 这条变更本身是写入共享环境，要并入同一个确认请求里，并在执行记录写成「前置配置 + 终态值」。
- 别把它写成缺陷：页面已有 hint 文案与错误 toast，只是不在你等待的那个时间窗里。

## 7. 探针脚本：仓库根与凭据

- **不要数 `parents[N]`**：同一脚本从 `outputs/…/evidence/` 移到 `repositories/automation/…/local-<bug>/`
  就会差一级，表现出来是 `.env` 文件全部 `exists()==False`、变量全 None。改为向上找含项目 profile 的
  `config/` 目录（或 `.env`）：
  `next(p for p in [HERE, *HERE.parents] if (p / 'outputs').is_dir() or (p / '.env').exists())`。
- 取到的凭据变量为 None 时**立刻 assert 报错**，不要带空串发请求：UAA 会返回 401，
  看上去像「服务端/权限问题」，实际是脚本没读到 `.env`，白查一轮。
- 凭据分三处：仓库根 `.env`（工具凭据，禅道/GitLab/飞书）、`outputs/<project>/.env`（项目项，如
  `TEST_SERVER_*`）、自动化仓自己的 `cases/<product>/.env`（`UAA_*`、`EPVS_HOST`）。探针按这三处找。

## 8. 用例措辞随实测修正

库默认文案与用例设想不同时（确认框是「是/否」而非「确定/取消」、全选计数取全量键而 DOM 只渲染
可见行），按实测改**用例措辞**并在摘要里注明「实测后修正」，不要记成缺陷；改完重跑用例校验与 gate。
