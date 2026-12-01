# 数据源只读保障

接共享数据库（测试/预发/生产）前读本文件。目标不是「声明我做了只读」，而是**让报告里的
每个勾都有实证**：哪一层、施加了什么、回读/实测结果是什么。

## 语句检查挡不住什么

只允许 `SELECT` / `WITH` / `SHOW` 是**最弱**的一层：`SELECT` 可以调用有副作用的函数
（PG 的 VOLATILE 函数、自定义聚合）。它只能防手滑写 `INSERT`，防不了刻意或间接的写。

三层，强度递增：

```text
account     数据库侧只读账号                最强，框架只能如实声明，无权验证
session     会话/事务级只读设置             强，框架可施加 + 回读 + 实测
statement   只允许 SELECT/WITH/SHOW         仅辅助，可被绕过
```

三层**可组合**，不是互斥选项。配置里要能表达「实际用了哪几层」。

## applied ≠ verified（最容易出错的一条）

**发出 SET 不等于生效。** 真实踩到的形状：

```python
conn = psycopg.connect(dsn, autocommit=True)
conn.execute("SET TRANSACTION READ ONLY")     # 看起来生效，实际什么都没做
```

PostgreSQL 文档明确：`SET TRANSACTION` *"sets the characteristics of the current
transaction. It has no effect on any subsequent transactions."* `autocommit=True` 下每条
语句自成一个事务，这条 SET 只作用于它自己那个已经结束的空事务。

所以每层必须记三个状态，缺一不可：

```text
declared   配置里声明了哪些层
applied    框架实际执行了哪些语句 / 传了哪些参数
verified   回读或实测确认生效 —— 不是「发过命令」
```

只记 `applied` 的后果：报告显示绿色的「会话级只读」，实际只有语句检查在工作，而读者以为
有数据库侧的硬保障。这是**比没有只读更糟**的状态——它让风险被误判。

## 各数据库的具体做法

### PostgreSQL

```python
# 会话默认只读（autocommit 下唯一有效的写法）
SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY

# 回读
SHOW default_transaction_read_only        -- 期望 on
```

`SET default_transaction_read_only = on` 亦可，但前者更直白地表达「整条会话只读」。
两种都要**回读**，不能因为语句没报错就算成功。

### ClickHouse

```python
# 建连时传，不能事后 SET —— readonly=1 之后用户已无权修改设置
{"readonly": 1, "allow_ddl": 0}

# 回读
SELECT name, value FROM system.settings WHERE name IN ('readonly', 'allow_ddl')
```

**`readonly=1` 单独不够。** 它限制读/写/改设置查询，但 `allow_ddl` 是独立维度、默认 `1`。
只传 `readonly=1` 时 DDL 仍可能被允许，必须两个一起给。

## 探针：不用建表也能验证

回读告诉你「设置是什么」，探针告诉你「限制到底生效没有」。两者都要——PG 那个坑里两个信号
都指向同一份设置，只有探针会真的写一次。

探针用 `CREATE TEMP TABLE`，只读生效时必然被拒：

- PG：只读事务下 `CREATE` 全禁（文档明确列出）
- CK：`readonly=1` 下临时表被拒，只有 `readonly=2` 才允许

因此验证**不需要在共享库建任何持久表，也不需要 DDL 授权**——这是能在生产库上安全执行的前提。

两条实现约束：

1. **探针必须绕过框架自己的语句检查**，直接打底层连接。用自己的检查器验证自己的检查器没有意义。
2. 探针真的写成功时要**清理掉**探针表，再报「只读未生效」。

```python
try:
    conn.execute("CREATE TEMP TABLE _probe(x int)")
except Exception as exc:
    return verified(True, f"写入被拒：{type(exc).__name__}")
cleanup_probe_table()
return verified(False, "探针写入竟然成功 —— 只读未生效")
```

读测试也要跑：只读不能把读也锁死，一个连得上但读不了的配置同样不可用。

## 账户层：框架无权验证

数据库侧只读账号由 DBA 保证，框架**没有能力**证明它生效。所以：

- 配置里只能声明（`readonly_account: true/false`）
- 报告里显示「未验证」，**不要渲染成对勾**——那是替 DBA 主张一件没验证过的事
- 要让账户层变成已验证，只能由项目侧提供只读账号并用一条已知会失败的写探针去测

同理，报告要显式列出三类警告（不是错误）：

```text
未使用数据库侧只读账号     → 只读由会话/语句保证，可被绕过
某层已施加但回读未生效     → 最危险的组合，必须点出来
没有任何一层通过验证       → 只读保障没有实证
```

## 凭据配置要兼容两种给法

只认完整 DSN（`PG_DSN`）会把一半项目的配置挡在门外。同时支持分项环境变量：

```text
PG_HOST / PG_PORT / PG_DATABASE / PG_USERNAME / PG_PASSWORD / PG_SSLMODE
```

完整 DSN 优先，缺失时再分项拼装；两者都没有才报配置错误，并在错误信息里列出两种方式。

## 怎么确认自己做对了：干预实验

只读控制最难自证——「设置了」和「生效了」在正常路径上表现一样。用**换回旧实现**裁决：

```text
改回 SET TRANSACTION READ ONLY → 探针必须报 verified=False
改回新实现                    → 探针必须报 verified=True
```

两行都符合，才说明检测器真能抓到问题。只跑新实现的成功路径不算验证——那种情况下
检测器是永远绿的，和检测器坏掉无法区分。

## 不覆盖的范围

- **API 侧写操作**：本层只管数据源直连查询，HTTP 请求的副作用不在其中。
- **一致性问题**：同一次执行内的查询 ≠ 与接口看到同一批数据。对账证据必须记录时间窗、
  过滤条件与一致性前提，这是另一件事，别拿「我开了只读」当数据一致性的证明。
