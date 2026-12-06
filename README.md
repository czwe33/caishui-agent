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
- **规则与权限**　先按企业、业务日期和启用状态筛选适用规则，再匹配相关段落并返回完整规则。管理页与 Agent 共用业务服务，按账号、企业和操作校验权限。
- **资料处理**　程序读取 Excel、Word、PDF 中的原生内容，OCR 识别扫描内容和图片中的文字，转录为 Markdown 并保留来源定位。用户资料按上传账号隔离。
- **上下文与恢复**　结合近期完整对话、会话信息、可回查摘要和跨会话偏好组装输入。模型运行中可以暂停、继续或追加要求。检查点保存执行进度，业务写入通过操作回执核实是否提交。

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
