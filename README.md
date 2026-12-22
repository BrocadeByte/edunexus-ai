# EduNexus 智能学习平台

**EduNexus AI 学习助手** 将课程推荐、学习进度查询和技术答疑放在同一个对话里。学生可以查询本周还剩多少学习任务，也可以选中一门课后追问“这门课适合我吗？”助手通过业务接口查询学习记录，结合会话上下文和已保存的学习偏好生成回答。

[Agent 源码](edunexus-ai-agent/) · [工作流](edunexus-ai-agent/app/graph/builder.py) · [业务工具](edunexus-ai-agent/app/tools/factory.py) · [对话记忆](edunexus-ai-agent/app/memory/) · [前端](edunexus-portal/)

## 一次提问如何得到回答

以 **“今天我该做什么？”** 为例，助手识别出待办查询后，直接调用 `query_my_action_items`。它并行查询课表、最近学习的课程、本周计划、今日积分、待支付订单和未使用的优惠券，按优先级整理待办。即使优惠券服务暂时不可用，学生仍能看到学习和订单提醒，回答也会标明缺失的数据来源。

```mermaid
flowchart TD
    A["学生提问"] --> B["校验身份和会话归属"]
    B --> C{"命中常用查询规则？"}
    C -->|是| D["学习咨询 Agent 直接调用工具"]
    C -->|否| E["结合上下文识别意图"]
    E --> F["选择一个专家 Agent"]
    F -->|需要业务数据| G["调用课程、学习、交易等服务"]
    D --> G
    F -->|直接回答| H["生成回答"]
    G --> H
    H --> I["通过 SSE 输出文本"]
    I --> J["保存回答和卡片参数，提交成功后发送卡片"]
```

### 意图路由与工具调用

LangGraph 每轮从 **5 类 Agent** 中选择一个执行。学习概览、今日待办、临期课程、待支付订单和临期优惠券支持规则直达。其他问题由模型选择 Agent，路由结果无法解析时再按规则判断。

| Agent | 学生提问 | 处理方式 |
| --- | --- | --- |
| 课程推荐 `recommend` | 推荐一门适合入门的 Java 课 | 搜索已上架课程，结合课程详情说明推荐理由 |
| 学习咨询 `consult` | 我这周的学习计划还差多少？ | 查询当前用户的学习计划与完成情况 |
| 知识答疑 `knowledge` | ArrayList 和 LinkedList 怎么选？ | 结合问题和上下文解释原理，给出代码示例 |
| 选课购买 `buy` | 帮我预览刚才第二门课的订单 | 确认课程指向，生成订单预览 |
| 通用对话 `general` | 学累了，想休息一下 | 处理日常交流与一般性问题 |

[工具注册表](edunexus-ai-agent/app/tools/factory.py)收录 **12 项业务工具**。服务端注入当前用户身份，模型只需提供关键词、课程编号等业务参数。查看学习概览时，助手并行读取课表、最近学习、每周计划和今日积分，汇总进度并提示临期风险。

### 从课程推荐到订单确认

1. **确定课程。** 启用会话记忆后，助手可根据已选课程解析“这门课”。如果学生说“第二门课”，但服务端无法核实前端卡片的展示顺序，助手会先询问课程名称或编号。
2. **生成预览。** `pre_place_order` 生成订单预览卡片。模型没有直接创建订单的工具。
3. **确认执行。** 用户明确确认后，独立的[确认服务](edunexus-ai-agent/app/tools/confirmation.py)校验用户归属、短期令牌、有效期和参数摘要，并使用稳定的幂等键防止重复下单。

## 会话上下文与跨会话记忆

两个功能默认关闭，可分别启用。会话上下文解决“刚才说的是哪门课”，跨会话记忆解决“换个会话后，举例还用哪种语言”。

|  | [会话上下文](edunexus-ai-agent/app/memory/context.py) | [跨会话学习偏好](edunexus-ai-agent/app/memory/long_term.py) |
| --- | --- | --- |
| 配置 | `CONTEXT_MEMORY_ENABLED=true` | `LONG_TERM_MEMORY_ENABLED=true` |
| 保存内容 | 最近多轮原文、较早消息的增量摘要、课程选择状态 | 学习目标、技术基础、兴趣、学习时间、回答语言等有限字段 |
| 写入时机 | 达到摘要阈值后压缩较早消息，记录摘要覆盖范围 | 明确要求记住时立即提取，普通对话在摘要推进或会话空闲后处理 |
| 读取时机 | 构建当前会话上下文时加载，需要细节时[补查历史原文](edunexus-ai-agent/app/memory/retrieval.py) | 生成会话回答时按用户读取，在输入预算允许时加入上下文 |

**跨会话示例**　在会话 A 说“请记住，我喜欢 Java，我偏好项目实战”，再新建会话 B 问“怎么练习集合框架？”。助手可以结合已保存的偏好，用 Java 项目练习来讲解。

- 提取规则只匹配用户原话。摘要推进时，系统检查新覆盖的原始消息。会话空闲 30 分钟后，后台任务每分钟扫描待处理消息，补上尚未触发摘要的短对话。
- 同一偏好以来源消息 ID 较新的记录为准，延迟处理的旧消息不会覆盖新偏好。数据保存在 MySQL，Redis 缓存最长 5 分钟。
- 当前使用中文规则提取，复杂表述和自定义代号可能无法保存。规则直达的业务查询和无状态接口 `/chat/text` 不读取跨会话偏好。

## 流式响应与会话管理

- **文本与卡片。** SSE 逐段发送文本。最终回答、卡片参数和运行状态在同一事务中提交，成功后再发送业务卡片。提交失败时返回错误事件。
- **停止生成。** 同一会话通过 Redis 租约协调写入。本地事件和 Redis Pub/Sub 传递停止信号，后台每秒补查一次，模型暂时没有输出时也能响应取消。
- **历史分页。** 首次默认返回最近 30 条消息，按时间正序展示。将响应中的 `nextBefore` 作为下一次请求的 `before` 参数即可向前翻页。
- **性能排查。** 按 `request_id` 查找 [`chat_request_metrics`](edunexus-ai-agent/app/core/chat_metrics.py)，查看首段文本延迟、总耗时、模型调用、工具查询和持久化耗时。模型返回完整用量时还会记录 Token 数。

## 主要接口

以下为 Agent 服务直连路径，经过平台网关时加上 `/ais` 前缀。

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| POST | `/session` | 创建会话 |
| POST | `/chat` | 发起 SSE 流式对话 |
| POST | `/chat/stop?sessionId=…` | 停止生成 |
| GET | `/session/{session_id}/messages?limit=30` | 分页读取历史消息 |
| POST | `/tool-confirmations/{confirmation_id}/execute` | 执行用户已确认的操作 |
| GET | `/health/live`、`/health/ready` | 检查进程存活状态及 Redis、Nacos 就绪情况 |

## 项目组成

| 模块 | 技术与职责 |
| --- | --- |
| [智能学习助手](edunexus-ai-agent/) | Python 3.11–3.13 + FastAPI + LangGraph + LangChain + SQLAlchemy + MySQL + Redis |
| [学习平台前端](edunexus-portal/) | Vue 3 + Vite，展示课程、学习记录、对话和业务卡片 |
| [网关](edunexus-gateway/)与[认证服务](edunexus-auth/) | Java 17 + Spring Boot + Spring Cloud + Nacos，负责路由、鉴权和服务发现 |
| [课程](edunexus-course/) · [搜索](edunexus-search/) · [学习](edunexus-learning/) | 提供课程信息、全文搜索、课表、学习计划和进度数据 |
| [交易](edunexus-trade/) · [营销](edunexus-promotion/) · [支付](edunexus-pay/) | 处理订单、优惠券和支付业务 |

## 本地运行 AI Agent

在 Windows PowerShell 中从仓库根目录执行。单元测试可独立运行，无需模型密钥或外部服务。

```powershell
cd edunexus-ai-agent
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
.\.venv\Scripts\python -m pytest
```

联调前准备 MySQL 和 Redis。首次配置可从[中文配置模板](edunexus-ai-agent/env.example.zh-CN)创建本地文件，已有配置会保留。

```powershell
if (-not (Test-Path .env)) { Copy-Item env.example.zh-CN .env }
```

在本地填写数据库、Redis、模型服务和业务接口配置。需要测试记忆时开启上文对应开关。真实凭据仅保存在本地或部署环境。执行数据库迁移后启动服务。

```powershell
.\.venv\Scripts\python -m alembic upgrade head
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8094
```

启动后打开 [OpenAPI 文档](http://127.0.0.1:8094/docs) 或检查 [服务状态](http://127.0.0.1:8094/health/ready)。通过网关联调时，需启用 Nacos 注册并启动对应的 Java 业务服务。更多细节见 [Agent 开发说明](edunexus-ai-agent/README.md) 和 [会话记忆配置](edunexus-ai-agent/CONTEXT_MEMORY.md)。
