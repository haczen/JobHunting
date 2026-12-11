<a href="https://linux.do"><img src="https://img.shields.io/badge/LINUX%20DO-%E7%A4%BE%E5%8C%BA-FFB003?style=flat-square" alt="LINUX DO 社区" /></a>
# 职猎 JobHunter

Android 端侧智能求职 Agent：在本机完成岗位巡查、契合度研判、破冰沟通、多轮代聊与简历定制。
所有简历、知识库、聊天记录与 API Key 只保存在手机本地。

## 功能

### 求职自动化
- 无障碍拟人操作：贝塞尔轨迹手势 + 微小抖动，降低风控特征
- 双循环调度：优先处理未读消息，清空后回到推荐流巡查
- 破冰打招呼、多轮代聊、按 HR 意图自动投递附件简历
- 双重熔断：本地敏感词规则（0 Token）+ 模型语义研判，识别外包/驻场/单休/薪资倒挂
- 悬浮 HUD：胶囊态与展开态，实时显示当前动作与模型输出

### 模型接入
- 四种协议：Chat Completions、Responses、Messages(Anthropic)、Gemini generateContent
- 一键拉取模型列表，自动兼容 `base/v1/models` 与 `base/models`
- 支持任意 OpenAI 兼容网关，Base URL 允许 http/https
- 每日 Token 预算熔断、请求审计

### 知识库与表达
- 本地知识库：项目、技能、成果、问答、偏好五类素材
- 支持导入 txt / md，按 Markdown 标题自动拆条
- 岗位检索结合 JD、HR 当前问题与最近对话，0 Token 本地匹配
- 代聊要求“讲到经历必须举证”：引用真实项目名 + 技术/做法 + 结果，禁止编造

### 简历
- 基础简历（Markdown）编辑
- 按岗位现场生成定制简历（重排真实素材，不新增经历）
- 生成结果可复制或分享

### 判定与阈值
- 契合度阈值可配置（默认 70 分），达到阈值的岗位视为意向岗位并进入沟通流程
- 历史记录与岗位详情按阈值显示分数状态

## 安装

### 从 Release 安装
在 Releases 页面下载最新 `app-debug.apk` 安装。要求 Android 8.0+（API 26）。

### 自行构建
```bash
gradle assembleDebug     # 需要 JDK 17 + Android SDK 34 + Gradle 8.7+
```
推送到 `main` 会自动构建并发布 Release。

## 快速上手

1. 安装后开启 **无障碍权限** 与 **悬浮窗权限**。
2. 右上角齿轮 → **模型 API 配置**：填 API Key、Base URL，点「拉取模型列表」选模型，选协议，保存并测试。
3. 齿轮 → **知识库**：点「导入」选择 txt/md，或手动新增条目。
4. 齿轮 → **个人简历与背景设定**：填写基础简历。
5. 齿轮 → **契合度阈值**：设置多少分以上算意向岗位。
6. 回到首页点「启动职猎」。

## 文档

- [架构说明](docs/ARCHITECTURE.md)
- [使用手册](docs/USAGE.md)
- [常见问题](docs/FAQ.md)
- [更新日志](docs/CHANGELOG.md)

## 数据与隐私

- 简历、知识库、聊天记忆、API Key 均存储在手机本地（Room + EncryptedDataStore）。
- 模型请求只发往你配置的服务地址。
- 知识库检索在本地完成，不产生模型费用。
- 安装包与仓库不包含任何个人档案；需要预置档案时，通过 adb 推送到 App 私有目录导入后自动删除。

## 合规与免责

- 请遵守目标招聘平台的服务协议，合理控制投递与沟通频率。
- 自动化操作存在账号受限风险，后果由使用者自行承担。
- 本项目仅用于个人求职效率提升与技术研究，禁止商业牟利与恶意滥用。

## 致谢

本项目在 [LuluAgent](https://github.com/fanyangcloud/LuluAgent)（Apache-2.0）的基础上二次开发，感谢原作者与贡献者开放的实现思路与工程基础。

## 许可证

Apache License 2.0，详见 [LICENSE](LICENSE)。
