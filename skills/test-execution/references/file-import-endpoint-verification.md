# 文件导入 / 上传接口的验收执行

适用于「页面下载模板 → 用户填写 → 上传解析 → 前端追加 / 后端落库」这一类导入型接口
（CSV / Excel / JSON 导入、批量配置导入）。核心结论先行：

**语义非法（起始大于结束、超上限）只是第一层；解析层非法（引号、编码）才是这类接口最常塌的地方。**

## 1. 先确认端点属于哪一半交付

导入功能常横跨两个部署：网关/前端仓（按钮、文件选择、追加行）+ 管理端/服务仓（模板下载、
解析、落库）。**逐个部署核镜像 tag，不要用一个仓的 tag 推定整套已上线**：

```bash
kubectl -n <ns> get deploy -o wide | grep -E 'admin|backend'
git -C <frontend-repo> merge-base --is-ancestor <feature-sha> <running-tag> && echo CONTAINS || echo MISSING
git -C <backend-repo>  log --oneline -1 <running-tag>
```

半交付（后端是分支 head、前端停在另一条分支）是常态：此时**接口层全可验，界面层一条都不能判**，
并把「页面上看不到按钮」写成环境版本差异而不是缺陷。用例备注逐个标环境与证据层。

## 2. 只读即可跑完的错误面

模板下载（静态资源）与解析（只解析不落库）**都是只读**，可以在共享测试环境直接跑，无需等确认；
真正需要确认的是「保存/落库」类用例与并发改写同一配置的用例。把这两类分开列，
一次性把只读面跑完，再把写面作为一个决策点交出去。

## 3. 必测的六组输入形态

| 组 | 形态 | 判据 |
|---|---|---|
| 模板 | 响应头 content-type / content-disposition / 文件名、前 3 字节是否 BOM、是否只有表头 | 与 PRD 契约逐项对齐，不只看 200 |
| 表头 | 缺列、近义词、列名带空格、列序调换、额外列 | 只要求必需列时列序与额外列应通过；带空格常不通过（需确认是否 trim） |
| 字段边界 | 数值上限、上限+1、超长 code、别名字符上限-1 / 上限 / 上限+1、全空格 | 错误 key 逐个记录，别只记 400 |
| 分隔符 | 别名含半角逗号、含双引号（转义 / 未转义）、含换行 | 未加引号 → 列数不一致；**未转义引号极易变成 5xx** |
| 编码 | UTF-8 带 BOM / 无 BOM / CRLF 行尾 / 整文件 GBK / **表头 UTF-8 + 数据行 GBK** | 最后一格是隐形杀手，见 §4 |
| 空输入 | 零字节文件、缺 file 字段、只有表头、表头+空行+数据 | 空数据一般返回空数组而非 400 |

## 4. 两个高频真缺陷

**4.1 解析层异常逃逸成 5xx。** CSV 解析器在**迭代记录时**抛的异常（未闭合引号、
引号与分隔符之间有裸字符）通常是 `UncheckedIOException` / `IOException` 包装，而代码的
`catch (IOException)` 往往只包住「打开流」那一步，迭代不在保护范围内 → 返回 500。
PRD 写的是「整份失败 400」，所以这是一个缺陷，不是可接受的输入拒绝。
构造三个形态确认：未转义双引号、未闭合引号、只有一个引号。对用户可见后果是前端
key 匹配不到、退化成通用失败文案；对运维是 5xx 告警噪声。判级看「用户能不能自己改对」：
能（报错指向格式）→ P2；不能 → 升级。

**4.2 混合编码静默污染。** 固定 UTF-8 解码 + `UnicodeReader` 跳 BOM 的实现里，
**整文件 GBK** 会因中文表头乱码而 400（看起来安全），但**表头 UTF-8、数据行 GBK** 能通过：
表头匹配成功、中文别名解成乱码字符串（合法字符串）、整份校验全过 → 200 且乱码落库。
所以只测整文件编码会把这条掩盖掉，必须单独构造混合文件：

```python
payload = HDR.encode("utf-8-sig") + "500,501,千\n".encode("gbk")
```

期望 vs 实际要写清：期望是「非 UTF-8 应被识别并拒绝（400 或明确提示）」，
实际是 200 + 乱码。中文 Windows 上 Excel 另存 CSV 默认就是 ANSI/GBK，这条命中率很高，
等级不低于 P1。

## 5. 框架级 400 不是契约级 400

`multipart` 里不带文件字段时，Spring 会先抛 `Required request part 'file' is not present`
（框架 400，无业务 errorKey）；PRD 往往把「未上传文件」写成业务错误 key（如
`...required`）。两者都返 400，但**错误 key 不同**：前端按 errorKey 映射文案时命中不了，
退化成通用失败提示。记录成「错误 key 覆盖不全」，不要因为状态码对就判通过。
构造时注意：用 `application/x-www-form-urlencoded` 打 multipart 端点会先得到 415，
那是你自己的构造错误，不是被测行为——必须用真的 multipart body（带一个无关字段）复测。

## 6. 探针写法

共享环境上跑导入探针用**本地脚本文件**（`write_file` 后 `riqor-py script.py`），不用
`python -c` 或 heredoc：中文表头、GBK 字节、引号转义在多层引号里必然被打坏。
依赖只有标准库时手写 multipart 即可，不必装 requests：

```python
boundary = "----b" + uuid.uuid4().hex
body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.csv"\r\n'
        f"Content-Type: text/csv\r\n\r\n").encode() + payload + f"\r\n--{boundary}--\r\n".encode()
```

取 token 走 OAuth2 password grant（`POST /services/uaa/oauth/token`，Basic client id/secret，
form `grant_type=password`），凭据取仓库 `.env`；不要把令牌写进产物，只写「已取得」与长度。
每个形态把 `status + errorKey + 关键字段取值` 落一份 JSON 到 scope 下的 `evidence/`，
execution-record 引用该文件而不是把 200 与 400 复制进表格。

## 7. 判定纪律

- 断言前先证明「这个响应确实来自含该提交的镜像」，再谈结果对错（见 §1）。
- 400 与 400 不等价：**errorKey 才是契约**。
- 同一形态连测 2–3 次再判缺陷，排除偶发。
- 与 PRD 沉默相关的行为（重复导入是否去重、未保存离开是否可接受）只记录现状，
  挂成 Q 项交产品裁决，不自行定性为缺陷。
