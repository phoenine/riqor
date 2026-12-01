# 项目环境变量

## 布局与优先级

- 仓库根 `.env` 只放所有项目共用的**工具凭据**（禅道、GitLab、飞书）。
- `outputs/<project>/.env`（与该项目产物同目录）放该项目的目标环境与凭据
  （测试服务器、PG、CK、RabbitMQ、Mage、Redis）。
- `outputs/<project>/.env.example` 由 `agent-next init` 生成，只记录变量名与非敏感示例。

进程环境优先，其次是 `outputs/<project>/.env`，最后是根目录 `.env`。
只有明确选定项目时才加载该项目的文件。用下面的命令检查已配置的变量，输出只包含名称和配置状态：

```bash
agent-next env --project <id> --group <group>
```

## 取证脚本

脚本接收明确的仓库根目录与项目 ID，复用 CLI 的加载函数：

```python
from tools.environment import load_project_environment

load_project_environment(repo_root, project=project_id)
```

它补齐进程中缺少的变量。脚本也可以传入 `environ` 字典，将解析结果限定在自己的配置对象中。
同一进程检查多个项目时，每次从相同的进程环境快照创建新字典，避免前一个项目的值进入后一个项目。
自动化套件独有的配置按其框架约定保存在套件中。缺少目标环境配置时，记录缺失的变量名和受影响的验证项。

## 迁移旧脚本

先定位脚本正在读取的凭据文件。如果还使用旧的产物目录布局，把确认属于该项目的设置迁到对应的
`outputs/<project>/.env`，再更新加载入口。用临时配置和同名键验证优先级，并单独检查两个项目的配置。
验证输出只记录变量是否配置，避免输出值。执行共享环境冒烟前遵循该环境的确认规则。
