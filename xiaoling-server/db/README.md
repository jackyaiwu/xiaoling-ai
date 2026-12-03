# XiaoLing Server PostgreSQL 数据库初始化规范

本文档说明 `xiaoling-server`（独立 Schema：`xiaoling`，共 20 张核心表）的数据库初始化表结构定义 (`DDL`) 与初始种子数据 (`Seed`) 脚本。

---

## 1. 目录结构

```text
xiaoling-server/db/
├── full/                                        # 【全量初始化基线集 (Full Set)】用于全新建库
│   ├── full_01_DDL.sql                          # 全量 DDL（初始化 xiaoling Schema、uuid_generate_v7 及 4 大域 20 张表）
│   └── full_02_Seed_local.sql                   # 本地/初始环境种子数据（数据字典、示例模型与智能体、RBAC 初始管理员）
├── delta/                                       # （可选）版本增量升级脚本按语义化版本号 (vX.Y.Z) 归档
└── README.md                                    # 本说明文档
```

> **数据表主键规范 (`UUIDv7`)**：业务表主键 `id` 及外键默认统一采用 `UUID PRIMARY KEY DEFAULT xiaoling.uuid_generate_v7()`；仅具备不可变天然唯一键的表（`dev_devices.device_id`、`sys_settings.key`、`sys_verify_codes.email`、`ai_traces.trace_id`）直接使用业务键作为主键。

---

## 2. 全新初始化命令指引

确保 PostgreSQL 15+ 已启动并已创建目标数据库用户与数据库（例如 `xiaoling`）：

```bash
PGPASSWORD=<your_password> psql -h 127.0.0.1 -U xiaoling -d xiaoling -f "xiaoling-server/db/full/full_01_DDL.sql"
PGPASSWORD=<your_password> psql -h 127.0.0.1 -U xiaoling -d xiaoling -f "xiaoling-server/db/full/full_02_Seed_local.sql"
```

> **安全提示**：`full_02_Seed_local.sql` 内置了初始管理员示例账号 `admin@example.com`（初始密码 `123456`），首次登录管理后台后请立即修改密码或替换为自有管理员账户。
