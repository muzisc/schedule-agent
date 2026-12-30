# 智航日程 · 多 Agent 个人日程规划助手

软件工程原理与应用课程设计。项目名称为“智航日程”，界面简称“智航助手”，工程代号为 `schedule-agent`。

系统面向高校学生，把课表、固定日程、任务截止时间和跨校区通勤放在一起考虑。用户输入目标后，系统可以回答问题、追问缺失信息，或生成带理由的计划草稿。**用户确认后，安排才会进入正式日历。**

## 技术栈

- 后端：FastAPI · SQLAlchemy 2.0（同步）· SQLite（默认）或 MySQL 8 · JWT · APScheduler
- Agent：LangGraph（StateGraph + 条件边）· 离线 mock（默认）或 OpenAI 兼容服务 · Pydantic 结构化输出
- 检索：字符 n-gram TF-IDF + 余弦相似度（零依赖、离线可用）
- 前端：Vue 3 · Vite · Element Plus · Pinia · 自绘周视图 · fetch 流式解析 SSE

## Windows 快速启动

本文件位于 `schedule-agent_3` 目录。安装和启动脚本位于上一级目录。完整解压后再运行，保留下面的目录结构。

```text
智航日程_schedule-agent/
├── 请先阅读.txt
├── 首次安装.cmd
├── 启动智航日程.cmd
└── schedule-agent_3/
    ├── README.md
    ├── backend/
    ├── frontend/
    └── docs/
```

### 新电脑或第一次解压

1. 准备 Python 3.12 和 Node.js 22 或 24（含 npm）。将完整项目解压到可写目录。
2. 联网双击 [启动智航日程.cmd](../启动智航日程.cmd)。首次运行时会自动调用 [首次安装.cmd](../首次安装.cmd)，安装依赖并创建本地配置和演示数据库。
3. 出现 `Setup complete` 后等待服务启动，浏览器会自动打开 [智航日程](http://127.0.0.1:5173/)。也可以提前单独运行安装脚本。
4. 演示账号为 `demo`，密码为 `123456`。首次安装默认使用 SQLite 和离线 `mock`，无需另装 MySQL 或申请模型密钥。

### 已经安装过

直接双击 **启动智航日程.cmd**。使用期间保留启动窗口，结束时回到该窗口按回车。只关浏览器不会停止服务。

| 本机地址 | 用途 |
|---|---|
| [前端首页](http://127.0.0.1:5173/) | 登录和操作系统 |
| [接口文档](http://127.0.0.1:8000/docs) | 查看 FastAPI 提供的接口和参数 |
| [后端健康检查](http://127.0.0.1:8000/api/health) | 判断后端是否正常响应 |

## 启动失败时怎么查

| 窗口提示或现象 | 处理方法 |
|---|---|
| 提示缺少 `backend/dev.db` | 如有历史数据，请优先从备份恢复。全新目录可运行“首次安装.cmd”初始化。 |
| 已有 `dev.db`，但丢失了 `.env` | 先备份数据库并找回原配置。安装脚本会在这种情况下停止，避免把已有数据库当成全新环境。不要删除数据库或用示例配置直接覆盖原设置。 |
| 找不到 Python、Node.js 或 Vite | 在 PowerShell 中分别运行 `py -3.12 -V`、`node -v` 和 `npm.cmd -v`，确认版本和安装情况。新解压目录需等首次安装完整结束。 |
| 端口 8000 或 5173 已被占用 | 先尝试打开首页。若已有一份项目在运行，可直接使用，或回到旧启动窗口按回车停止后再启动。 |
| 浏览器没有自动打开 | 等窗口显示访问地址后手动打开前端首页。若仍无法连接，检查后端健康地址和窗口中最先出现的错误。 |

**数据保护**　`init_db.py --reset` 会删除已有表并重新建表，会清空原有数据。正常安装、启动和排查故障都不需要这个参数。分享项目时请排除 `.env`、本地数据库、密钥、虚拟环境和依赖缓存。

## 在终端中启动

在本文件所在目录打开 PowerShell，运行以下命令。加上 `--no-browser` 可关闭自动打开浏览器的行为。

```powershell
& "..\启动智航日程.cmd"
```

## 三个演示场景

建议使用演示账号。实际时段由当前日期、课程、已有安排、班次和个人偏好共同决定。

1. **固定考试与校车**　在“智能规划”输入“下周二15:30从将军路去天目湖考试”。若已有冲突或无车，先查看提示。条件允许时系统追问时长，选“90 分钟”后核对去程和考试。点“一起加入日历”会正式保存这组安排。返程提示只供参考，班次来自随包数据，不提供实时余票或订票服务。
2. **长任务和反馈重排**　选 7 天，输入“写课设报告，预计4小时，每天最多2小时”。观察总工作量和每日分布。点“提意见重排”，输入“这次每天最多1小时”，点“提交并记住”。比较两版草稿。反馈会单独保存，只想预览时可放弃新草稿。
3. **时间不足**　把规划范围改成 1 天，再输入原来的 4 小时任务和每天 2 小时上限。核对已排入和未排入的分钟数。打开“运行记录”查看执行步骤和使用的模式。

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

以下 PowerShell 命令从本文件所在的 `schedule-agent_3` 目录执行，需先完成安装。后端测试使用 [测试配置](backend/tests/conftest.py) 创建临时 SQLite 数据库，并强制使用离线模式。

```powershell
# 后端测试和语句覆盖率
Push-Location .\backend
.\.venv\Scripts\python.exe -X utf8 -m pytest -o addopts= -q --cov=app --cov-report=term
Pop-Location

# 前端生产构建
Push-Location .\frontend
npm.cmd run build
Pop-Location
```

本机验证结果为 **18 个测试文件、152 项后端测试全部通过**，前端生产构建通过。全新数据库初始化创建 18 张表。测试通过率和语句覆盖率分开统计，覆盖率以本次命令输出为准。

可在 `backend` 目录用虚拟环境的 Python 运行 [排程演示](backend/scripts/demo_plan.py) 或 [性能基准](backend/scripts/bench.py)。基准测试区分纯排程计算和离线接口耗时，结果受机器和数据规模影响。

### 可选配置

- 使用真实模型时，在本地 `backend/.env` 中设置 `LLM_MODE=openai`，填写 `LLM_API_KEY`、`LLM_BASE_URL` 和 `LLM_MODEL`，保留原数据库地址与随机生成的 `JWT_SECRET`，重启后在运行记录核对实际模式。在线请求可能向模型服务发送输入并产生费用。
- 使用 MySQL 时，请先配置独立的数据库连接，并在确认目标库后手动初始化。首次安装脚本只自动初始化默认的本地 SQLite 库。切换连接不会自动迁移原有数据。

## 课程设计报告

- [1. 软件领域调研与需求构思](docs/1.%20软件领域调研与需求构思.docx)
- [2. 软件需求规格说明书](docs/2.%20软件需求规格说明书.docx)
- [3. 软件设计规格说明书](docs/3.%20软件设计规格说明书.docx)
- [4. 软件测试报告](docs/4.%20软件测试报告.docx)
