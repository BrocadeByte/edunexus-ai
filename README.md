<a id="top"></a>
<h1 align="center">EduNexus AI · 智能学习平台</h1>

<p align="center">
  <strong>把课表、学习计划和课程问答放进同一段对话</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11%E2%80%933.13-3776AB?style=for-the-badge&amp;logo=python&amp;logoColor=white" alt="Python 3.11 至 3.13"/>
  <img src="https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&amp;logo=fastapi&amp;logoColor=white" alt="FastAPI"/>
  <img src="https://img.shields.io/badge/LangGraph-1C3C3C?style=for-the-badge&amp;logo=langgraph&amp;logoColor=white" alt="LangGraph"/>
  <img src="https://img.shields.io/badge/Java-17-B45309?style=for-the-badge" alt="Java 17"/>
  <img src="https://img.shields.io/badge/Spring_Cloud-599225?style=for-the-badge&amp;logo=spring&amp;logoColor=white" alt="Spring Cloud"/>
  <img src="https://img.shields.io/badge/Vue-3-318763?style=for-the-badge&amp;logo=vuedotjs&amp;logoColor=white" alt="Vue 3"/>
</p>

<p align="center">
  <a href="#highlights">核心亮点</a> ·
  <a href="#architecture">系统架构</a> ·
  <a href="#agents">意图路由</a> ·
  <a href="#memory">对话记忆</a> ·
  <a href="#start">本地启动</a> ·
  <a href="#api">接口与排查</a> ·
  <a href="#code">源码导航</a>
</p>

---

## 今天先学什么？

假设今天是周四，你计划这周学完 7 节《Java 集合框架》，目前学完了 2 节。课程还有 3 天到期。下面是助手根据这些示例数据整理的待办。

> **学生**　今天我该做什么？
>
> **助手**　继续学习《Java 集合框架》　**紧急**<br/>
> **原因**　课程将在 3 天后到期。本周已完成 2/7 节，按计划今天应至少完成到第 4 节。<br/>
> **行动**　前往「个人中心 → 我的课程」继续学习。

助手用课程 ID 把来自不同接口的“即将到期”和“进度落后”合成一条待办。周四的目标是 4 节，今天再学 2 节就能赶上进度。

[查看待办计算与排序规则](edunexus-ai-agent/app/services/action_items.py) · [查看学习概览](edunexus-ai-agent/app/services/learning_overview.py)

<a id="highlights"></a>

## ✨ 核心亮点

<table>
<tr>
<td width="50%" valign="top">

### 🧭 5 类 Agent，12 项业务工具

每轮由一个 Agent 负责回答。查课表时读取个人学习记录，选课时搜索已上架课程，知识答疑时结合上下文讲解代码。

“今天我该做什么？”这类常用问题可以直接查业务数据，省去模型选择工具的步骤。

[工作流](edunexus-ai-agent/app/graph/builder.py) · [工具清单](edunexus-ai-agent/app/tools/factory.py)

</td>
<td width="50%" valign="top">

### 📋 一次查询，汇总六项数据

今日待办并行读取课表、最近学习、本周计划、今日积分、待支付订单和未使用优惠券。

若优惠券服务超时，助手会标明缺失的来源，继续展示可用的课程和订单提醒。

[数据聚合](edunexus-ai-agent/app/tools/business.py)

</td>
</tr>
<tr>
<td width="50%" valign="top">

### 🧠 换个会话，沿用学习偏好

同一会话保留近期原文和较早内容的摘要，必要时可以回查原话。开启长期记忆后，新会话也能沿用已保存的学习目标和举例习惯。

[上下文管理](edunexus-ai-agent/CONTEXT_MEMORY.md) · [偏好提取](edunexus-ai-agent/app/memory/long_term.py)

</td>
<td width="50%" valign="top">

### 🛒 先预览，再确认下单

模型可以生成订单预览。用户明确确认后，独立接口校验用户、有效期和订单参数，再用幂等键防止重复下单。

如果无法核实“第二门课”指哪一门，助手会先询问课程名称或编号。

[课程选择](edunexus-ai-agent/app/memory/business.py) · [订单确认](edunexus-ai-agent/app/tools/confirmation.py)

</td>
</tr>
</table>

<a id="architecture"></a>

## 🏗️ 系统架构

学生端通过 Spring Cloud Gateway 访问 FastAPI 服务。LangGraph 选择处理问题的 Agent，业务工具向 Java 微服务查询课程、进度和订单，回答通过 SSE 逐段返回。

```mermaid
flowchart TB
    UI["Vue 3 学生端"] <-->|HTTP / SSE| GW["Spring Cloud Gateway"]
    subgraph AI["智能学习助手"]
        API["FastAPI · 身份与会话校验"]
        API --> R{"意图路由"}
        R -->|常用查询| C["学习咨询"]
        R -->|其他问题| A["选择一个专家 Agent"]
        C --> T["业务工具"]
        A -->|需要平台数据| T
        A <--> M["对话模型"]
        API <--> DB[("MySQL · 消息、摘要、偏好")]
        API <--> RD[("Redis · 缓存、租约、取消信号")]
    end
    GW <-->|HTTP / SSE| API
    T --> S["课程 · 搜索 · 学习 · 交易 · 营销"]
```

| 模块 | 技术 | 主要职责 |
| --- | --- | --- |
| [智能学习助手](edunexus-ai-agent/) | Python + FastAPI + LangGraph + LangChain | 路由、工具调用、对话记忆与流式输出 |
| [数据与会话](edunexus-ai-agent/app/repositories/) | SQLAlchemy Async + Alembic + MySQL + Redis | 保存消息、记录执行状态、协调同一会话的并发写入 |
| [网关](edunexus-gateway/)与[认证](edunexus-auth/) | Java 17 + Spring Boot 3.3.5 + Spring Cloud + Nacos | 请求转发、用户认证与服务发现 |
| [学生端](edunexus-portal/) | Vue 3 + Vite + Pinia + Element Plus | 课程浏览、个人中心、对话和业务卡片 |

<a id="agents"></a>

## 🧭 一轮对话由谁回答？

[路由节点](edunexus-ai-agent/app/graph/single_route.py)先匹配学习概览、今日待办、临期课程、待支付订单和临期优惠券这五类常用查询。其余问题由模型结合上下文返回结构化路由结果。模型路由不可用或解析失败时，系统再用[规则](edunexus-ai-agent/app/graph/routing.py)判断。

| Agent | 可以这样问 | 处理方式 |
| --- | --- | --- |
| 课程推荐 `recommend` | 我学过 Java 基础，下一门课选什么？ | 搜索已上架课程，结合课程详情说明推荐理由 |
| 学习咨询 `consult` | 我最近在学什么？ | 汇总课表、最近学习、本周计划和今日积分 |
| 知识答疑 `knowledge` | 为什么 HashMap 不能保证遍历顺序？ | 结合当前问题和对话上下文解释原理，给出示例 |
| 选课购买 `buy` | 帮我看看这门课的订单价格 | 先确定课程，再调用 `pre_place_order` 生成预览 |
| 通用对话 `general` | 学了一下午，有点累了 | 处理日常交流和一般性问题 |

**业务数据如何隔离？** 服务端从可信上游获取当前用户身份，校验会话归属，再把用户和请求标识传给工具。模型只需提供课程编号、搜索词等业务参数。查询学习进度时，工具使用的是当前登录学生的身份。

<a id="memory"></a>

## 🧠 助手什么时候记住信息？

| | 会话上下文 | 跨会话学习偏好 |
| --- | --- | --- |
| 典型问题 | “刚才选的那门课讲什么？” | “换个会话，还能用我习惯的语言举例吗？” |
| 读取范围 | 当前用户的当前会话 | 同一用户的不同会话 |
| 主要内容 | 近期原文、增量摘要、课程选择和[历史补查](edunexus-ai-agent/app/memory/retrieval.py)结果 | 兴趣、学习方向、技术基础、学习时间和讲解偏好等 |
| 启用方式 | `CONTEXT_MEMORY_ENABLED=true` | `LONG_TERM_MEMORY_ENABLED=true` |

两个开关默认关闭，可以分别启用。启用会话上下文后，系统只对新增的较早消息生成摘要，并记录已经覆盖到哪条消息。摘要失败时保留原有进度，下一轮可以继续处理。

**跨会话示例**

1. 开启长期记忆，在会话 A 发送“请记住，我喜欢 Java，我偏好项目实战”。助手会列出实际保存的偏好。
2. 用同一账号新建会话 B，问“怎么练习集合框架？”生成回答时，助手可以参考已保存的偏好，给出 Java 小项目练习。
3. 若习惯改变，可以说“请记住，我更喜欢先讲原理”。同类偏好以较新的用户消息为准。

<details>
<summary><strong>没有说“记住”，系统也会保存吗？</strong></summary>

开启长期记忆后，系统会在两个时机检查普通对话中已完成轮次的用户原话。

- **摘要更新后**，检查这次摘要新覆盖的原始消息。提取依据是学生说过的话，摘要文本只用于会话上下文。
- **会话空闲满 30 分钟后**，后台任务每分钟扫描一次待处理消息，覆盖尚未触发摘要的短对话。

偏好写入 MySQL，Redis 最多缓存 5 分钟，更新后会清除对应缓存。读取时按用户隔离，并受模型输入预算限制。删除会话不会同时清除已保存的跨会话偏好。

当前使用中文规则提取有限字段，复杂表达和自定义代号可能无法保存。直接命中规则的业务查询和无状态接口 `/chat/text` 不读取这些偏好。

</details>

<a id="start"></a>

## 🚀 本地启动

### 1. 准备 Agent 环境

使用 Python 3.11–3.13、MySQL 和 Redis。以下命令从仓库根目录的 Windows PowerShell 执行。

> **数据库前提**　当前 [Alembic 迁移](edunexus-ai-agent/migrations/README.md)依赖平台已有的 `chat_session` 表。使用空库时，先准备平台基础表。升级已有数据库前请备份。

```powershell
cd edunexus-ai-agent
python -m venv .venv
.\.venv\Scripts\python -m pip install -e .
if (-not (Test-Path .env)) { Copy-Item env.example.zh-CN .env }
```

参照[中文配置模板](edunexus-ai-agent/env.example.zh-CN)填写本地 `.env`，避免将真实凭据提交到 Git。

| 用途 | 配置项 |
| --- | --- |
| 数据库与缓存 | `DATABASE_URL`、`REDIS_URL` |
| 对话模型 | `MODEL_BASE_URL`、`MODEL_API_KEY`、`CHAT_MODEL` |
| 课程与学习查询 | 课程、搜索、学习等服务的 `*_SERVICE_URL` |
| 网关接入 | `NACOS_ENABLED`、`NACOS_SERVER_ADDR` 和可被网关访问的服务地址 |

### 2. 迁移并启动服务

```powershell
.\.venv\Scripts\python -m alembic upgrade head
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8094
```

打开 [OpenAPI 文档](http://127.0.0.1:8094/docs) 查看请求格式。[就绪接口](http://127.0.0.1:8094/health/ready)检查 Redis 和 Nacos 状态。数据库、模型和业务接口的连通性需要分别确认。

### 3. 接入学生端

上面的命令仅监听本机。网关在其他主机上运行时，需将监听地址和 Agent 注册到 Nacos 的实例地址调整为网关可达的内网地址。

完整联调需要运行 Nacos、网关、认证和相关 Java 业务服务，并让 Agent 以 `ai-agent-service` 注册。通过可信网关传递用户身份，避免将 Agent 端口直接暴露到公网。

前端默认使用 `api.edunexus.com`。如果使用自定义网关地址，请同时核对[普通请求配置](edunexus-portal/src/config/proxy.js)和[聊天流式请求地址](edunexus-portal/src/pages/layouts/index.vue)。从仓库根目录另开一个终端运行以下命令。

```powershell
cd edunexus-portal
npm ci
npm run dev
```

Vite 默认端口为 `18082`，实际访问地址以终端输出为准。

<a id="api"></a>

## 📡 接口与排查

下表使用 Agent 直连路径。经过平台网关时加上 `/ais` 前缀，例如 `POST /ais/chat`。

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| POST | `/session` | 创建会话，取得 `sessionId` |
| POST | `/chat` | 传入 `sessionId` 和 `question`，接收 SSE 事件 |
| POST | `/chat/stop?sessionId=…` | 停止当前生成任务 |
| GET | `/session/{session_id}/messages?limit=30` | 分页读取消息，下一页用 `nextBefore` 作为 `before` 参数 |
| POST | `/tool-confirmations/{confirmation_id}/execute` | 执行用户确认的操作 |
| GET | `/health/live`、`/health/ready` | 查看进程和依赖状态 |

<details>
<summary><strong>为什么先看到文字，稍后才收到课程或订单卡片？</strong></summary>

文本通过 `1001` 事件逐段返回。最终回答、卡片参数和运行状态在同一事务中保存，提交成功后才发送 `1003` 卡片事件。提交失败时返回 `1004` 错误事件。客户端收到 `1002` 后结束本轮接收。

</details>

<details>
<summary><strong>模型长时间没有输出，如何停止回答？</strong></summary>

同一会话通过 Redis 租约协调写入。停止请求通过本地事件和 Redis Pub/Sub 通知正在生成回答的实例，后台还会每秒检查一次取消状态，无需等待下一个文本片段。

</details>

<details>
<summary><strong>如何区分模型响应慢、工具查询慢和保存慢？</strong></summary>

按 `request_id` 查找 `chat_request_metrics` 日志。先看首段文本延迟 `first_text_ms` 和总耗时 `total_ms`，再查看 `stage_ms` 中的路由、模型、工具和持久化耗时。部分阶段相互嵌套，不能直接相加。供应商返回完整用量时还会记录 Token 数。

</details>

<a id="code"></a>

## 📁 源码导航

| 想了解的实现 | 建议从这里开始 |
| --- | --- |
| 一条消息如何进入工作流 | [聊天接口](edunexus-ai-agent/app/api/chat.py) → [对话服务](edunexus-ai-agent/app/services/chat.py) → [LangGraph 工作流](edunexus-ai-agent/app/graph/builder.py) |
| 如何向模型提供历史信息 | [会话准备](edunexus-ai-agent/app/services/chat_run.py) → [上下文构建](edunexus-ai-agent/app/memory/context.py) → [输入预算](edunexus-ai-agent/app/memory/budget.py) |
| 如何从对话调用平台服务 | [工具定义](edunexus-ai-agent/app/tools/factory.py) → [工具执行](edunexus-ai-agent/app/tools/governance.py) → [微服务客户端](edunexus-ai-agent/app/clients/) |
| 如何管理流式任务 | [运行状态](edunexus-ai-agent/app/memory/run_store.py) · [生命周期](edunexus-ai-agent/app/services/chat_lifecycle.py) · [请求指标](edunexus-ai-agent/app/core/chat_metrics.py) |

[Agent 开发说明](edunexus-ai-agent/README.md) · [前端开发说明](edunexus-portal/README.md) · [返回顶部](#top)
