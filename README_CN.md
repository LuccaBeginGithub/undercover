[English](./README.md) · [中文](./README_CN.md)

# UnderCover

## 1. 项目简介

UnderCover 是一个基于 Agent 的旅行险理赔自动化系统。Agent 分析保单与证据、计算赔付金额，并批量审理案件。持久化工作流保存审理进度，确定性规则约束赔付金额，待签批款项由高级理赔员审批。系统通过独立评估衡量 Agent 配置变更能否改善理赔决定。

![理赔队列与 Copilot 侧栏，显示待签批赔款及转人工的案件](./assets/readme-claims-queue.jpg)

*Copilot 列出待签批的 CLM-1010 和转人工的 CLM-1018。截图由 Playwright 从运行中的面板截取，使用虚构案件、本地 Auth 和脚本化模型响应。*

## 2. 核心功能

- **多 Agent 并发审理。** LangGraph 调度器将每个案件交给独立的审理图。一次批量调度由一个 worker 副本接收，在该进程内最多并发审理 25 个案件。
- **持久化与故障恢复。** 每次审理尝试使用独立的线程 ID 保存检查点。worker 租约失效后，后续调度可在另一副本上恢复同一案件；后端在接受写入前核验任务归属。
- **赔付计算与结算。** Python 代码依次处理单项限额、第三方补偿、免赔额和保障上限。批准金额必须与当前审理线程的计算结果逐分一致，案件锁和每案唯一的支付记录防止重试导致重复付款。
- **人工审批。** 需要签批的队列案件在 LangGraph 中断点暂停。高级理赔员可以在同一数据库事务中签批并记录等额模拟付款，也可以附注退回，保留原决定及退回原因。
- **MCP Gateway 与 Context Service。** 七个只读工具提供保单条款、计划限额和治理资料，并附来源信息。网关按凭证限制可用工具，对 Agent 付款另设 1,000 美元上限。
- **评估、评分与自改进。** 系统在带标签案件的副本上评估决定，另用评分模型对照人工参考答案评价理由。候选配置经人工批准后，还要在留出集上达到目标、至少一项指标的提升超过噪声阈值，且各项退步都在容忍范围内，才会启用。
- **理赔员 Copilot。** Copilot 以当前登录理赔员的权限查询案件、发起和跟踪任务、退回决定。付款确认绑定到卡片展示的决定版本，重启后仍可继续确认。
- **Langfuse 可观测性。** 开启追踪后，每次案件审理尝试的模型与工具调用归入同一会话，并按需标记任务 ID 和改进轮次 ID。数据库另行记录工作耗时及供应商返回的 token 用量与费用。

## 3. 系统架构

下图展示 Docker Compose 的调用路径。后端保存业务记录，先在数据库中预留任务，再通知 worker。理赔 Agent 和 Copilot 在独立服务中运行各自的图，将检查点写入共享数据库。本地开发默认使用 SQLite，直接访问 Context。

```mermaid
flowchart LR
    UI["React · TypeScript"] -->|登录| Auth["Supabase Auth"]
    UI -->|JWT| API["Backend · FastAPI"]
    API -->|POST /invocations| Agent["Agent · LangGraph"]
    API -->|POST /invocations| Chat["Handler Copilot · LangGraph"]
    Agent -->|领取任务与写回结果| API
    Chat -->|以理赔员身份调用| API
    Agent -->|MCP| GW["MCP Gateway · Starlette"]
    Chat -->|只读 MCP| GW
    GW -->|HTTP| API
    GW -->|MCP| CTX["Context · FastMCP"]
    API -->|SQLAlchemy Core| DB[("PostgreSQL")]
    Agent -->|检查点| DB
    Chat -->|检查点| DB
    Agent --> OR["OpenRouter"]
    Chat --> OR
    API -->|Judge| OR
```

## 4. 评估与验证

| 验证项 | 结果与条件 |
| --- | --- |
| 并发调度 | 单个 worker 设置为 25 路并发，**104.10 秒完成 26 案**。该次运行使用 SQLite、DeepSeek 和直连 MCP，关闭记忆功能。 |
| 留出集准确率 | 25 案的**准确率为 96%**（决定一致且赔付误差不超过 1 美元）。**直通率为 80%**，计入批准和拒赔案件，含等待签批的批准案件。 |
| 检查点恢复 | 在 PostgreSQL 双副本测试中，原 worker 写入九个检查点后中止。测试使租约提前过期，另一副本恢复同一线程，仅记录一个决定和一笔 **420 美元**模拟付款。 |
| 防止重复支付 | 在 PostgreSQL 环境中重启 Copilot 后，首次确认仅记录一笔 **1,420 美元**模拟付款，再次确认返回 HTTP 409。 |
| SQL 性能 | 对同一批 Supabase 记录执行预算预检，查询从 **30 次、7.296 秒**降至 **3 次、0.597 秒**，估算结果一致。 |
| 自动化检查 | 已记录的离线验证通过了 **168 个 Python 测试、18 个前端测试、11 个 Playwright 测试**及 5 项服务导入检查。验证使用本地 Auth 和脚本化模型，跳过了 11 个可选 PostgreSQL 用例。 |

运行条件和详细测量见[运行时验证](./docs/STATUS.md#runtime-verification)、[Copilot 验证](./docs/STATUS.md#copilot-verification)和 [SQL 回放记录](./docs/STATUS.md#round-two-recovery-and-verification)。

## 5. 快速启动

**本地运行。** 使用 Python 3.12、uv 和 Node.js 26。在仓库根目录创建 `.env`，填写下列变量，并使用[理赔员名册](./data/handlers.json)中的邮箱创建 Supabase Auth 账号。

| 变量 | 配置值 |
| --- | --- |
| `VITE_SUPABASE_URL`、`VITE_SUPABASE_PUBLISHABLE_KEY` | Supabase 项目地址和客户端可发布密钥。项目需启用非对称 JWT 签名。 |
| `UNDERCOVER_API_KEY` | 后端和理赔 worker 共用的随机密钥，至少 32 个字符。 |
| `OPENROUTER_API_KEY` | 用于真实模型推理和评分的供应商密钥。可选填 `MODEL_NAME`，指定支持工具调用的非 GPT 模型。 |

在仓库根目录依次运行以下命令。

```sh
uv sync
npm install
npm run dev
```

打开 `http://localhost:5173` 并登录。首次启动时，后端会初始化新的 SQLite 数据库。API 文档位于 `http://127.0.0.1:8000/docs`。

**Docker Compose 部署。** 在同一份 `.env` 中，为 `UNDERCOVER_COPILOT_KEY`、`UNDERCOVER_CONTEXT_KEY`、`UNDERCOVER_GATEWAY_KEY` 和 `UNDERCOVER_GATEWAY_CONTEXT_KEY` 分别设置不同的随机值。使用已有 PostgreSQL 时，配置 `DATABASE_URL` 后即可启动。

```sh
docker compose up --build -d --wait
```

如需本地 PostgreSQL 容器，将 `UNDERCOVER_POSTGRES_PASSWORD` 设为 URL 安全的密码，并使用下方的覆盖配置启动。

```sh
docker compose -f compose.yaml -f compose.postgres.yaml up --build -d --wait
```

Compose 的面板地址为 `http://127.0.0.1:8000`。两种数据库方案均使用 Supabase Auth 登录。[安装指南](./setup/INSTRUCTIONS.md) · [本地配置](./docs/STATUS.md#run-locally) · [Compose 配置](./docs/STATUS.md#run-with-docker-compose)

## 6. 项目来源

本项目跟随 Edward Donner 的 *AI FDE: The Forward Deployed Engineer & Agentic AI Architect* 课程开发。

目前已完成主要功能实现、本地运行及 Docker Compose 部署验证，云端部署尚未实现。
