# 财税 Agent

面向财务人员的财税工作台。财务人员可以查询发票和银行流水、汇总收支、按企业规则复核票据，并登记和跟进待补事项。对话中可上传业务资料、调整任务范围，也可配置 Agent 和 Skill 处理新的业务流程。

[观看系统演示（中文配音与字幕）](demo/demo.mp4) · [中文字幕](demo/demo.zh-CN.srt) · [演示数据与复现步骤](demo/README.md)

## 系统设计

```mermaid
flowchart LR
    UI[Vue 工作台] --> API[FastAPI]
    API --> G[LangGraph 对话主图]
    G -->|分派与交接| SA[子 Agent]
    G -->|调用| IN[发票缺项检查子图]
    G -->|按需读取| K[规则知识库与上传资料]
    API --> B[业务服务与权限校验]
    G -->|工具调用| B
    G -->|保存上下文与运行进度| DB[(MySQL / SQLite)]
    B --> DB
```

- **Agent 编排**　主图根据工具结果推进任务，发票缺项由专用子图检查。主 Agent 按能力描述分派，子 Agent 独立运行，通过结构化交接产物回传结果。Agent、工具、Skill 和知识范围可以配置。
- **业务授权**　管理页与 Agent 共用业务服务。查询和写入都按当前账号、目标企业和操作类型校验。
- **任务恢复**　模型运行中可以暂停、继续或追加要求。检查点保存执行进度，业务写入通过操作回执核实是否提交。

### 财税资料处理

用户在对话中上传 Excel、Word 或 PDF。Agent 按任务读取需要的部分，转录内容可回查原件。

```mermaid
flowchart LR
    subgraph Process[处理流程]
        direction TB
        Extract["内容提取<br/>程序读取原生文字和表格<br/>OCR 识别扫描页和图片"]
        Convert["Markdown 转录<br/>合并程序读取和 OCR 识别的内容"]
        Save["分段保存<br/>每段保留对应的来源位置"]
        Extract --> Convert --> Save
    end
    subgraph Source[来源回查]
        direction TB
        File["定位原件<br/>按文件编号找到上传资料"]
        Position["定位原文<br/>按页码、正文块或单元格范围回查"]
        File --> Position
    end
    Process --> Source
    classDef stage fill:#dce9f4,stroke:#005a8a,color:#17354a
    classDef keyStep fill:#005a8a,stroke:#005a8a,color:#ffffff
    class Extract,Save,File,Position stage
    class Convert keyStep
```

### RAG · 基于元数据过滤的父子文档检索

完整规则是父文档，规则段落是子文档。系统先确定哪些规则适用，再按任务决定怎样读取。

```mermaid
flowchart LR
    subgraph Filter[适用性过滤]
        direction TB
        Scope["确定业务范围<br/>企业与业务日期"]
        Eligible["筛选规则<br/>启用状态、生效日期与可查范围"]
        Latest["确定适用规则<br/>同一规则取最近生效的记录"]
        Scope --> Eligible --> Latest
    end
    subgraph Read[规则读取路径]
        direction TB
        Check["发票缺项检查<br/>读取所有适用规则全文<br/>提取必填字段和金额条件"]
        Search["自然语言问规则<br/>匹配相关段落<br/>返回完整规则及出处"]
    end
    Filter --> Read
    classDef stage fill:#dce9f4,stroke:#005a8a,color:#17354a
    classDef keyStep fill:#005a8a,stroke:#005a8a,color:#ffffff
    class Scope,Eligible,Check,Search stage
    class Latest keyStep
```

### 上下文管理与四层记忆

四层记忆保存不同用途的信息。上下文管理在 LangGraph 主图每次调用模型前，按本轮任务和 token 预算从这些信息中取用所需内容。

| 记忆层 | 保存内容 | 何时使用 |
| --- | --- | --- |
| **滑动窗口** | 最近的完整对话回合，包括用户原话、运行中追加的消息与最终答复 | 从最新回合往前选，按剩余 token 预算连续保留整轮 |
| **会话元数据** | 最近成功查询的企业、日期和对象编号，以及运行和工具调用引用 | 为「刚才那张票」「企业改了，日期照旧」等表达提供定位线索 |
| **结构化档案** | 按用户存储的文字偏好、展示偏好、报告口径等跨会话约定 | 有效通用偏好按限量载入，带企业或业务范围的档案由 Agent 按需读取 |
| **对话摘要** | 模型概括的同会话早期目标、限制、更正和进度，每条记录来源 `message_id` | 有新内容移出窗口时按预算增量更新。需要精确信息时按来源编号回查原文 |

```mermaid
flowchart LR
    W[滑动窗口] --> C[上下文组装]
    S[会话元数据] --> C
    P[结构化档案] --> C
    H[对话摘要] --> C
    U[本轮请求与工具结果] --> C
    C --> M[模型调用]
    W -->|较早回合移出窗口| H
```

- **输入预算**。先给系统指令、工具定义、本轮请求及工具证据留出空间，再分配近期历史和摘要的预算。附件、规则和历史工具结果通过工具按需读取。
- **摘要回源**。摘要模型返回 `{message_id, summary}`，服务端检查结构与来源编号，原消息保留在会话记录中。`read_context_source` 可以按消息编号回查，或按运行编号与工具调用编号读取工具结果。
- **检查点与续办**。LangGraph 用会话编号作为 `thread_id`，由 SQL Checkpointer 保存图状态、节点写入、会话元数据和摘要。暂停后沿原运行恢复，并使用当前权限继续执行。

[上下文组装](backend/app/services/context_service.py) · [用户档案](backend/app/services/agent_memory_service.py) · [SQL 检查点](backend/app/services/checkpoint_service.py)

## 本地启动

需要 Python 3.13 和 Node.js 22.18+（22.x）或 24.12+。以下命令从仓库根目录开始，适用于 PowerShell。

### 1. 安装后端依赖

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-rag.txt
Copy-Item .env.example .env
New-Item -ItemType Directory -Force data/kb | Out-Null
Copy-Item ../demo/rules/*.md data/kb/
```

在 macOS 或 Linux 上可用 `source .venv/bin/activate`、`cp .env.example .env`、`mkdir -p data/kb`、`cp ../demo/rules/*.md data/kb/` 替换上面的激活、复制和建目录命令。

### 2. 配置环境变量

编辑 `backend/.env`。先用 `python -c "import secrets; print(secrets.token_hex(32))"` 生成本地 JWT 密钥。

| 变量 | 演示配置 |
| --- | --- |
| `DATABASE_URL` | `sqlite:///./data/demo.sqlite3`，首次运行自动创建数据库。也可填写已创建的 MySQL 数据库地址。 |
| `JWT_SECRET_KEY` | 填入上一步生成的密钥。 |
| `EMBEDDING_LOCAL_FILES_ONLY` | 首次联网下载设为 `false`。模型已在本地缓存时可设为 `true`。 |
| `LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL` | 填写支持工具调用的 OpenAI 兼容服务地址、密钥和模型名。使用模型服务时才需要。 |
| `AGENT_CONTEXT_WINDOW_TOKENS`、`AGENT_MAX_INPUT_TOKENS`、`AGENT_HISTORY_WINDOW_TOKENS` | 按使用的模型窗口配置。例如 32K 模型可先配置 `32768`、`20000`、`16000`。 |

### 3. 导入演示数据并启动

仍在 `backend` 目录执行以下命令。设置密码时自选至少 8 个字符，终端会要求输入两次。

```powershell
python -m app.import_seed --file ../demo/seed.json
python -m app.set_user_password demo-admin
python -m app.set_user_password demo-reader
python -m app.services.kb_service
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

首次建立索引会下载中文向量模型。暂时没有模型服务时，可以登录体验发票、流水、待办以及账号和 Agent 配置管理，使用 AI 对话前再配置模型并重启后端。

另开终端，从仓库根目录启动前端。

```powershell
cd frontend
npm ci
npm run dev
```

打开 [本地工作台](http://localhost:5173)。`demo-admin` 可以访问两个模拟企业与系统管理，`demo-reader` 只读松岭科技的发票与流水。演示数据、规则和附件均为自编样例。

## 代码入口

| 目录 | 用途 |
| --- | --- |
| `backend/app/services` | 主图、子 Agent、上下文管理、业务服务和知识库 |
| `backend/app/models` | 业务、会话、偏好、检查点、回执等持久化模型 |
| `frontend/src/views` | AI 工作台和业务管理页面 |
| `demo` | 公开演示数据、附件、视频与复现步骤 |

```text
后端回归（backend 目录）  python -m unittest discover -s tests
前端构建（frontend 目录） npm run build
```
