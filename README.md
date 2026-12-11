# 职猎 JobHunter

Android 端侧智能求职 Agent。基于 **[LuluAgent](https://github.com/fanyangcloud/LuluAgent)**（Apache-2.0）二次开发，在原有 BOSS 直聘自动化能力上补齐了：

- 多协议模型接入（Chat Completions / Responses / Messages / Gemini）
- 模型列表自动拉取
- 本地知识库（支持导入 txt / md）
- 岗位定制回复
- 现场生成针对性简历

> 本项目遵循 Apache License 2.0。原始版权归 BossAgent Contributors 所有，二次开发部分见 [NOTICE](NOTICE) 与 [docs/CHANGES.md](docs/CHANGES.md)。

---

## 功能

### 求职自动化（继承自上游，仍为 BOSS 单平台）
- 无障碍拟人操作：贝塞尔轨迹手势 + 抖动，降低风控特征
- 双循环调度：先处理未读消息，再巡查推荐流
- 破冰沟通、多轮代聊、自动投递附件简历
- 本地敏感词 + 模型语义双重熔断（外包、驻场、单休、薪资倒挂）
- 悬浮 HUD：胶囊态 / 控制台态

### 本次新增
| 能力 | 说明 |
|---|---|
| 全协议适配 | Chat Completions、Responses、Messages(Anthropic)、Gemini generateContent |
| 模型列表 | 配置页一键拉取 `/v1/models`，点击填入模型名 |
| 知识库 | 项目/技能/成果/问答素材，本地检索（0 Token），按岗位自动取材 |
| 文件导入 | 知识库支持导入 txt / md，按标题自动拆条，免复制粘贴 |
| 岗位定制回复 | 代聊与破冰会注入该岗位 JD + 命中的素材，禁止编造 |
| 现场定制简历 | 填岗位信息 → 生成该岗位专用简历 → 复制 / 分享 |

---

## 安装与构建

### 方式一：GitHub Actions 自动打包（推荐）
推送到 `main` 或手动触发 `Build APK`，在 Actions 产物里下载 `jobhunter-debug`。

### 方式二：Android Studio
用 Android Studio 打开仓库根目录，Gradle Sync 后直接运行。

环境要求：JDK 17、Android SDK 34、Gradle 8.7+（对应 AGP 8.5.2）。

> 仓库内 `gradle/wrapper` 只包含 `gradle-wrapper.properties`，没有 wrapper jar；本地若要使用 `./gradlew`，先执行一次 `gradle wrapper`。

---

## 使用流程

1. 安装后开启 **无障碍权限** 与 **悬浮窗权限**。
2. 右上角齿轮 → **模型 API 配置**：填 Key、Base URL、点「拉取模型列表」选模型、选协议，保存并测试连通。
3. 齿轮 → **知识库（岗位素材）**：点「导入」选 txt/md，或手动新增；项目细节、量化成果写得越具体，生成质量越高。
4. 齿轮 → **个人简历与背景设定**：填基础简历。
5. 回首页点 **启动**，Agent 开始巡查、评估、打招呼与代聊。
6. 需要针对某个岗位投递时，用 **岗位定制简历** 现场生成一版。

---

## 数据与隐私

- 简历、知识库、聊天记忆、API Key 全部保存在手机本地（Room + EncryptedDataStore）。
- 模型请求只发往你配置的服务地址。
- 知识库检索在本地完成，不产生模型费用。

---

## 合规与免责

- 请遵守目标招聘平台的服务协议，控制投递与沟通频率。
- 自动化操作存在账号受限风险，后果由使用者自行承担。
- 本项目仅用于个人求职效率提升与技术研究，禁止商业牟利或恶意滥用。

## 许可证

Apache License 2.0，详见 [LICENSE](LICENSE)。二次开发基于 [fanyangcloud/LuluAgent](https://github.com/fanyangcloud/LuluAgent)，请保留原始版权声明。