# 智航日程 · 多 Agent 个人日程规划助手

软件工程原理与应用课程设计。项目名称为“智航日程”，界面简称“智航助手”，工程代号为 `schedule-agent`。

系统面向高校学生，把课表、固定日程、任务截止时间和跨校区通勤放在一起考虑。用户输入目标后，系统可以回答问题、追问缺失信息，或生成带理由的计划草稿。**用户确认后，安排才会进入正式日历。**

## 首次运行

### 1. 先将 `backend/.env.example` 复制为 `backend/.env`

在 `backend` 文件夹中复制一份 [`.env.example`](backend/.env.example)，将副本命名为 **`.env`**，保留原模板。**如果已有 `.env`，直接编辑现有文件，不要覆盖。** 注意文件名末尾不能有 `.txt`。

也可以在本文件所在的 `schedule-agent` 目录打开 PowerShell（终端一），执行以下命令。已有 `.env` 时会自动跳过复制。

```powershell
cd backend
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

打开 `backend/.env`。模板预选了 MySQL 和在线模型。如果要用 SQLite 和离线模式演示，请将原有的 `DATABASE_URL` 和 `LLM_MODE` 两行改为以下内容，确保每项只有一行生效。

```dotenv
DATABASE_URL=sqlite:///./dev.db
LLM_MODE=mock
```

- **使用 MySQL** 时，先启动 MySQL 服务，按模板填写 `DATABASE_URL` 中的用户名、密码、主机、端口和数据库名。切换数据库不会自动迁移已有数据。
- **使用 DeepSeek** 时，按下文“接入 DeepSeek 真实模型”配置。SQLite 和 MySQL 都可以配合真实模型使用。

### 2. 安装依赖、初始化数据库并启动后端（终端一）

准备 **Python 3.11 及以上版本** 和 **Node.js（含 npm，推荐 22 或 24）**。保存 `.env` 后，在终端一的 `backend` 目录执行以下命令。如果上一步是手动复制文件，请先在项目根目录打开 PowerShell 并执行 `cd backend`。

```powershell
pip install -r requirements.txt -r requirements-dev.txt
python scripts/init_db.py
uvicorn app.main:app --reload --port 8000
```

初始化会创建数据表并导入演示账号、课程、班车和待办。**不要在日常启动时使用 `--reset`**，它会删除原有数据表再重建。若已有数据库仅需更新班车时刻和《校区通勤指南》，可在 `backend` 目录单独运行 `python scripts/refresh_transit_data.py`，无需重建数据库。

- [接口文档](http://127.0.0.1:8000/docs)
- [健康检查](http://127.0.0.1:8000/api/health) 返回结果中包含 `"status":"up"` 即表示后端已启动。

### 3. 启动前端（终端二）

保持后端运行，在项目根目录（本文件所在目录）打开第二个终端，执行以下命令。

```powershell
cd frontend
npm install
npm run dev
```

打开 [智航日程](http://127.0.0.1:5173/)，使用演示账号登录。

```text
用户名：demo
密码：123456
```

## 接入 DeepSeek 真实模型（可选）

在 [DeepSeek 开放平台](https://platform.deepseek.com/api_keys) 创建 API Key。打开 `backend/.env`，保留原有数据库配置，按 [DeepSeek 官方调用示例](https://api-docs.deepseek.com/zh-cn/) 更新以下三项。

```dotenv
LLM_MODE=openai
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=deepseek-flash
```

再从以下两种方式中选择一种保存密钥。项目优先读取 `LLM_API_KEY`，其值为空时才读取操作系统中的 `DEEPSEEK_API_KEY`。

### 方式一：设置 Windows 用户变量（推荐）

1. 在 `backend/.env` 中保留空值 `LLM_API_KEY=`。
2. 在 Windows 开始菜单搜索并打开“编辑账户的环境变量”，在上方的“用户变量”区域点击“新建”。若变量已存在，选择“编辑”。
3. 变量名填写 `DEEPSEEK_API_KEY`，变量值粘贴自己的 API Key，点击“确定”保存。
4. 关闭旧终端并重新打开。若使用 VS Code 内置终端，请重启 VS Code，让新进程读取用户变量。

### 方式二：写入本地 `backend/.env`

将文件中的 `LLM_API_KEY` 改为自己的密钥。请替换下方示例值，不要将真实密钥写入 `.env.example` 或随项目提交。

```dotenv
LLM_API_KEY=替换为自己的DeepSeek密钥
```

### 检查配置是否生效

启动或重启后端，登录后打开“设置”，确认“当前模式”为“真实模型”、Key 显示“已配置”，并关闭“强制离线”。在“智能规划”中生成一次计划，再到“运行记录”查看该次请求的模式和执行步骤。“已配置”仅表示程序读到了密钥，密钥是否有效还需通过实际请求验证。

在线调用会向模型服务发送相关输入，可能产生费用。要恢复离线演示，将 `LLM_MODE` 改回 `mock` 并重启后端即可。

## 再次启动与停止

依赖和数据库准备好后，后续只需在两个终端分别进入对应目录并启动服务。停止时，在两个终端中分别按 `Ctrl+C`。

| 终端 | 进入目录 | 启动命令 |
|---|---|---|
| 后端 | `cd backend` | `uvicorn app.main:app --reload --port 8000` |
| 前端 | `cd frontend` | `npm run dev` |

## 常见问题

- **安装依赖时提示 GBK 解码错误**。在当前 PowerShell 窗口执行 `$env:PYTHONUTF8 = "1"`，再重新运行安装命令。
- **PowerShell 提示禁止运行 npm.ps1**。可改用 Windows 命令提示符（CMD）执行前端命令。
- **后端尝试连接 MySQL**。未配置 `DATABASE_URL` 时，程序会尝试连接 MySQL。使用 SQLite 时，检查文件名是否为 `backend/.env`、是否误存为 `.env.txt`，以及系统环境变量中是否已有同名配置。
- **端口占用或页面无法请求接口**。前端将 `/api` 请求转发到 `127.0.0.1:8000`。检查后端健康地址，确认旧版本已停止，并按前端终端显示的地址访问页面。
- **设置了密钥仍显示离线**。检查 `LLM_MODE=openai` 和“强制离线”开关。使用 Windows 用户变量时，请确认变量名为 `DEEPSEEK_API_KEY`，再从新打开的终端启动后端。

## 三个演示场景

建议使用演示账号。实际时段由当前日期、课程、已有安排、班次和个人偏好共同决定。

1. **固定考试与校车**　在“智能规划”输入“下周二15:30从将军路去天目湖考试”。若已有冲突或无车，先查看提示。条件允许时系统追问时长，选“90 分钟”后核对去程和考试。点“一起加入日历”会正式保存这组安排。返程提示只供参考，班次来自随包数据，不提供实时余票或订票服务。
2. **长任务和反馈重排**　选 7 天，输入“写课设报告，预计4小时，每天最多2小时”。观察总工作量和每日分布。点“提意见重排”，输入“这次每天最多1小时”，点“提交并记住”。比较两版草稿。反馈会单独保存，只想预览时可放弃新草稿。
3. **时间不足**　把规划范围改成 1 天，再输入原来的 4 小时任务和每天 2 小时上限。核对已排入和未排入的分钟数。打开“运行记录”查看执行步骤和使用的模式。

## 技术栈

- 后端：FastAPI · SQLAlchemy 2.0（同步）· SQLite（本地演示）或 MySQL 8 · JWT · APScheduler
- Agent：LangGraph（StateGraph + 条件边）· 离线 mock 或 OpenAI 兼容服务 · Pydantic 结构化输出
- 检索：字符 n-gram TF-IDF + 余弦相似度（零依赖、离线可用）
- 前端：Vue 3 · Vite · Element Plus · Pinia · 自绘周视图 · fetch 流式解析 SSE

## 系统如何处理请求

前端使用 Vue 3、Vite、Element Plus 和 Pinia，通过 HTTP 调用 Python FastAPI 后端。后端用 SQLAlchemy 访问数据库，用 LangGraph 组织工作流。页面通过 SSE 接收规划进度。程序负责计算时间、选择班次和检查冲突，在线模型可用于理解目标、提取任务和生成说明。

[工作流定义](backend/app/agents/graph.py) 共注册 10 个节点。每次请求只经过所需的分支，节点数也不代表模型数量。

```text
router 判断意图
├── 查询或闲聊 → responder → 返回回答
├── 固定日程   → fixed     → 追问、提示冲突或保存草稿
├── 取消安排   → cancel    → 追问、提示或保存调整草稿
└── 普通规划或重排 → planner → 直接回答或进入排程
                     └── scheduler → validator
                           ├── 有硬冲突 → repairer → narrator → persist
                           └── 无硬冲突 → narrator → persist
```

- **排程**　扣除睡眠、课程、固定日程和通勤等占用，优先处理需要跨校区通勤的任务，再给普通任务寻找合适的空档。普通任务按每日预算拆分，单块最长 90 分钟。采用贪心策略，不保证全局最优。
- **冲突处理**　时间重叠、超出每日上限、错过截止时间等需要处理。普通排程最多修复 3 轮，硬冲突数量不再减少时可提前停止。固定考试保留原时间，跨校区考试至少提前 30 分钟到达。
- **采用与放弃**　普通草稿支持勾选条目，采用前会复查排程条件。固定日程和必要去程需要一起确认，确认后追加到日历并保留普通生效计划。放弃草稿不会采用其中的安排。
- **提醒与进度**　APScheduler 每 60 秒扫描到期的站内提醒。可按时段记录完成情况，未完成的普通任务可预览重排后再确认。
- **问答与偏好**　课表和班次从结构化数据查询。校园说明采用字符 n-gram、TF-IDF 和余弦相似度检索。符合规则的反馈可保存为个人偏好，用户可以查看和删除记忆。
- **课程管理**　支持手动录入和导入教务系统导出的 HTML 表格型 `.xls` 课表。设置学期第一周的起始日期后，系统可按教学周筛选课程。

## 从页面找到源码

| 想了解的问题 | 从这里开始 |
|---|---|
| 点击“生成计划”时发送什么 | [规划页面](frontend/src/views/PlanningView.vue) · [前端请求](frontend/src/api/index.js) |
| 后端如何接收请求和返回进度 | [计划接口](backend/app/api/plans.py) · [流程调度](backend/app/agents/orchestrator.py) |
| 如何区分查询、固定日程和普通任务 | [工作流](backend/app/agents/graph.py) · [节点实现](backend/app/agents/nodes.py) |
| 如何检查考试时间和校车 | [固定日程处理](backend/app/services/appointments.py) · [班次数据](backend/seeds/bus_timetable.py) |
| 如何拆分任务、查找空档和修复冲突 | [排程入口](backend/app/services/planning_engine/engine.py) · [分配](backend/app/services/planning_engine/assign.py) · [校验](backend/app/services/planning_engine/validate.py) · [修复](backend/app/services/planning_engine/repair.py) |
| 如何保存草稿、确认安排和创建提醒 | [计划服务](backend/app/services/planning_service.py) · [提醒服务](backend/app/services/reminder_service.py) |
| 如何恢复未完成任务和检索资料 | [任务恢复](backend/app/services/task_recovery.py) · [知识检索](backend/app/services/retrieval.py) · [个人记忆](backend/app/services/memory_service.py) |
| 数据存在哪里 | [数据模型](backend/app/models/) · [建表脚本](backend/scripts/init_db.py) · [演示数据](backend/seeds/demo_data.py) |

## 常用接口

| 方法 | 地址 | 用途 |
|---|---|---|
| POST | `/api/auth/login` | 登录 |
| POST | `/api/assistant/ask` | 查询课程、班车和校园资料 |
| POST | `/api/plans/generate` | 同步生成计划或回答 |
| POST | `/api/plans/generate/stream` | 流式生成，连续 120 秒无进度时超时 |
| GET | `/api/plans/draft` | 获取最近一份草稿 |
| POST | `/api/plans/{plan_id}/apply` | 确认选择并创建提醒 |
| POST | `/api/plans/{plan_id}/discard` | 放弃草稿 |
| POST | `/api/plans/{plan_id}/feedback` | 保存反馈，返回重排目标和上一版计划编号 |
| POST | `/api/plans/reschedule` | 预览所选普通任务的重排结果 |
| GET | `/api/schedule/week` | 读取一周的课程、日程和计划 |
| GET | `/api/runs/{run_id}` | 查看运行详情 |

**确认接口的已知差异**　需求 AC09 约定重复采用返回 409。当前实现对已生效或已确认计划的等价重试返回 200，新增提醒为 0。草稿过期等状态冲突可返回 409。复核时请区分这两种情况。

## 开发和测试

以下 PowerShell 命令从本文件所在的项目根目录执行，需先安装前后端运行依赖。后端测试使用 [测试配置](backend/tests/conftest.py) 创建临时 SQLite 数据库，并强制使用离线模式。

```powershell
# 后端测试和语句覆盖率
Push-Location .\backend
pytest -o addopts= -q --cov=app --cov-report=term
Pop-Location

# 前端生产构建
Push-Location .\frontend
npm run build
Pop-Location
```

本机验证结果为 **18 个测试文件、152 项后端测试全部通过**，前端生产构建通过。全新数据库初始化创建 18 张表。测试通过率和语句覆盖率分开统计，覆盖率以本次命令输出为准。

可在 `backend` 目录用同一 Python 环境运行 [排程演示](backend/scripts/demo_plan.py) 或 [性能基准](backend/scripts/bench.py)。基准测试区分纯排程计算和离线接口耗时，结果受机器和数据规模影响。

### 登录密钥

首次使用时，可在终端运行 `python -c "import secrets; print(secrets.token_urlsafe(48))"` 生成随机值，填入本地 `backend/.env` 的 `JWT_SECRET`。已有配置请保留原密钥。分享项目时请排除本地 `.env`、数据库和密钥。

## 课程设计报告

- [1. 软件领域调研与需求构思](docs/1.%20软件领域调研与需求构思.docx)
- [2. 软件需求规格说明书](docs/2.%20软件需求规格说明书.docx)
- [3. 软件设计规格说明书](docs/3.%20软件设计规格说明书.docx)
- [4. 软件测试报告](docs/4.%20软件测试报告.docx)
