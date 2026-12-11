# 架构说明

## 分层

```
app/src/main/java/com/lulu/agent/
├── accessibility/   无障碍驱动层：节点遍历、拟人手势、页面任务
├── dispatcher/      调度层：抢占式双循环、有限状态机、广播契约
├── agent/           智能体层
│   ├── scout/         页面巡查与 JD 清洗
│   ├── evaluator/     本地规则过滤 + 模型契合度研判
│   ├── communicator/  破冰、代聊、意图识别、熔断
│   ├── supervisor/    验证码拦截、连续失败熔断
│   └── knowledge/     知识库检索与档案导入
├── llm/             认知层：多协议传输、提示词、解析、限额
├── data/            持久层：Room、加密配置、仓库
├── floating/        悬浮层：胶囊态与展开态 HUD
└── ui/              界面层：主页、手账、详情、设置、知识库、简历
```

## 运行链路

```
启动
  └─ TaskDispatcher 抢占式调度
       ├─ 优先：InspectMessageListTask → 命中未读 → ChatDialogueTask
       │        └─ CommunicatorAgent 生成回复（含知识库素材）→ 发送 → 可选发简历
       └─ 空闲：ScrollFeedTask → InspectDetailTask → EvaluatorAgent
                └─ 达标（≥ 阈值）→ SendGreetingTask → 进入会话
```

## 关键设计

### 页面识别
不依赖单一控件 id。详情页判定同时接受：
- 已知完整 view id
- view id **后缀**匹配（兼容改版后的命名差异）
- 详情页专有文案（立即沟通 / 职位描述 / 岗位职责）
- 薪资样式文本（`K·`、`元/天` 等）

连续多次未命中时兜底进入数据提取，避免卡死在“未检测到特征元素”。

### 模型协议
`OpenAiCompatibleTransport` 按协议构造请求体并解析响应：

| 协议 | 路径 | 说明 |
|---|---|---|
| Chat Completions | `chat/completions` | 支持 `response_format` JSON |
| Responses | `responses` | 支持 `text.format` 与 `store:false` |
| Messages | `v1/messages` | Anthropic 格式，`max_tokens` + `system` |
| Gemini | `v1beta/models/{model}:generateContent` | `systemInstruction` + `generationConfig` |

模型列表优先请求 `{base}/v1/models`，失败回退 `{base}/models`；宽松解析并支持从原文提取 id。

### 知识库检索
`KnowledgeRetriever` 做本地字面匹配（英文按词、中文二元组），标题/标签/正文分别加权；
查询由「岗位 JD + HR 当前消息 + 最近 4 轮对话」组成；无命中时回退到权重最高的条目，
保证代聊始终有真实案例可引用。

### 阈值
`AppSettings.getMatchThreshold()`（默认 70）统一控制：
- `EvaluatorAgent` 是否判定通过
- 历史记录与详情页的分数状态展示
- 意向岗位判定

## 数据表

| 表 | 用途 |
|---|---|
| jobs | 岗位、JD、评估结果、沟通状态 |
| companies | 公司信息 |
| chat_messages | 多轮对话记忆 |
| knowledge | 知识库素材（分类/标题/内容/标签/权重） |
| llm_audit_log | 模型调用审计（场景、Token、耗时） |

数据库版本 4，含 2→3、3→4 迁移。
