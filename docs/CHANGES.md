# 变更记录（相对上游 LuluAgent）

上游：https://github.com/fanyangcloud/LuluAgent （Apache-2.0，Copyright 2026 BossAgent Contributors）

## 2.0.0

### 品牌与构建
- 应用更名为「职猎 JobHunter」，`applicationId` 改为 `com.jobhunter.agent`，版本号 2.0.0(5)
- 新增 `NOTICE`，保留上游版权与修改说明
- 新增 GitHub Actions 自动构建 APK（`assembleDebug`）

### 模型层：全协议 + 模型列表
- `ApiProtocol` 扩展为四种：Chat Completions、Responses、Messages(Anthropic)、Gemini generateContent
- `OpenAiCompatibleTransport`：
  - 按协议构造请求体（含 Gemini 的 `systemInstruction` / `generationConfig`）
  - 按协议解析响应与 token 用量
  - 新增 `listModels()`，兼容 `data[].id` 与 `models[]`
- `LlmConfig`：
  - 支持 http/https 根地址（便于接自建网关）
  - 新增 `modelsEndpoint()`
  - Gemini 协议按模型名动态拼 `v1beta/models/{model}:generateContent`
- `DeepSeekClient.listModels()` 对外暴露

### 知识库
- 新增 `KnowledgeEntity` / `KnowledgeDao`，数据库版本 3 → 4（含迁移）
- `KnowledgeRetriever`：本地字面检索，英文按词、中文按二元组，标题/标签/正文分别加权，0 Token
- `KnowledgeRepository`：CRUD + 按岗位检索
- `KnowledgeBaseActivity`：新增/编辑/停用/删除，支持**导入 txt / md**（按标题自动拆条）

### 岗位定制回复
- `PromptManager.buildDialogueRequest`：注入该岗位 JD + 命中素材 + 历史对话
- `PromptManager.buildGreetingRequest`：同样注入素材
- 明确约束「只引用真实素材，禁止编造」

### 现场定制简历
- `ResumeTailorPrompt` / `ResumeAnalysisPrompt`
- `PromptManager.buildTailoredResumePrompts`
- `DeepSeekClient.generateTailoredResume`（非 JSON 文本、预算熔断、审计）
- `ResumeTailorActivity`：生成 → 复制 / 分享

## 未完成

- 多平台适配（智联 / 51job / 58 / 鱼泡）尚未实现。每个平台的无障碍页面结构、手势节奏与验证码形态不同，需抽 `PlatformProfile` 并逐平台真机验证。
- 知识库为字面匹配，未引入向量检索。
- 本机无 Android 工具链，代码未经本地编译，依赖 CI 构建验证。