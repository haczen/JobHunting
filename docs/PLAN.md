# JobHunting 总体规划(AI 求职托管系统)

## 0. 目标
多平台(Boss直聘/智联/51job/58同城/鱼泡)账号托管 + 岗位嗅探 + 按要求择优 + 按岗位自动生成定制简历 + 受控投递/沟通。

## 1. 抓包现状(protocols/ 五份,已核对)
| 平台 | 登录态载体 | 岗位列表 | 简历 | 备注 |
|---|---|---|---|---|
| 51job | Cookie(guid/51job/ps/slife) + URL 参数 api_key=51job&timestamp | 已有: cupid.51job.com/open/noauth/recommend/web (字段完整) | 未抓 | HR 名片 /open/noauth/hr/card/{hrUid}; 登录有极验 |
| 智联 | Cookie(at/rt/c_user_id) + x-zp-* 头 | recommend-tag 已抓,但返回 list 为空,无样本 | preview-standardnode 已有(结构完整) | 请求体含 at/rt/resumeNumber |
| Boss直聘 | Cookie(wt2/__zp_stoken__/zp_at) + zp_token/token/traceId 头 | 未抓 | 未抓 | 仅登录/首页/vip/info; 有网易易盾 |
| 58同城 | Cookie(PPU/58uname/id58 等) | 未抓 | 未抓 | 仅登录与个人中心 |
| 鱼泡 | token 头(JSON body) | 未抓 | webflow/save、submit、myDetail 已有 | 简历创建流程完整 |

结论: 只有 51job 可立即做岗位嗅探; 其余平台需补抓(见第 6 节)。

## 2. 架构
```
[Web 控制台] <-> [API 网关/调度] <-> [平台适配器 x5] -> 各平台
                    |-> 岗位库(SQLite->PG)  |-> 画像/技能图谱
                    |-> 匹配引擎(规则+向量+LLM) |-> 简历工坊(模板+LLM)
                    |-> 账号保险箱(加密 Cookie/Token) |-> 风控/限速器
                    |-> 通知(QQ/邮件)
```
统一适配器接口(每个平台一个实现):
- `session_check()` 登录态是否有效 / `refresh()` 续期
- `search(query, city, salary, page)` -> `[JobRaw]`
- `detail(job_id)` -> `JobRaw`
- `greet(job_id, text)` / `apply(job_id, resume_id)`
- `list_resumes()` / `push_resume(resume)`
- `inbox()` 消息/面试邀请拉取

## 3. 统一数据模型
- Job: platform, job_id, title, company, salary_min/max/unit, city, district, exp, degree, tags[], jd_text, hr{id,name,active}, published_at, url, raw_json, fingerprint(跨平台去重: 公司+标题+城市+薪资)
- Account: platform, alias, credential_blob(加密), status, last_check, daily_quota
- Profile: 技能点库(skill, level, evidence, years)、项目经历库(每条打技能标签)、求职意向(城市/薪资/行业/排除公司)
- Application: job, resume_version, status(待审/已投/已读/回复/面试/拒绝), 时间线

## 4. 核心功能
1. **账号托管**: 凭证导入(抓包 Cookie/Token)、保活心跳、失效告警、多账号轮换。
2. **岗位嗅探**: 按意向定时拉取,增量去重,新岗位 5 分钟内入库; 变更(薪资/下架)追踪。
3. **择优匹配**: 硬条件过滤(城市/薪资/学历/年限/黑名单) -> 技能覆盖度打分 -> LLM 读 JD 判断匹配与风险 -> 综合分排序,输出理由。
4. **岗位定制简历**: 从 JD 抽取要求技能 -> 在技能/项目库里选相关条目并重排 -> LLM 改写要点(只允许使用库内真实经历,禁止编造) -> 输出 PDF/DOCX + 回填各平台在线简历; 每个版本留痕。
5. **受控投递/沟通**: 默认半自动(生成后人工确认), 可开全自动; 打招呼话术按 JD 生成。
6. **看板**: 岗位流、匹配分、投递漏斗、账号健康、每日报告。

## 5. 拓展想法
- 薪资/技能市场画像: 聚合岗位库, 看本地(如永州/长沙)热门技能与薪资带宽, 指导补技能。
- 技能差距分析: 对目标岗位 Top N 统计缺失技能, 给学习清单。
- HR 活跃度评分: 优先投递活跃 HR(51job 有 activeStatus)。
- 面试管家: 邀请入日历、面试题预测、复盘记录。
- 公司背调: 汇总规模/融资/评价, 标红风险岗(培训贷、刷单类)。
- 校招/实习专线: 账号看起来是在校生,单独做实习/应届通道。
- 多渠道通知: QQ/微信推送新高分岗位与面试邀请。

## 6. 补抓清单(实现前必须)
- Boss: 岗位搜索 joblist、岗位详情、打招呼、聊天列表; 另需记录 __zp_stoken__ 生成方式(JS 签名,可能要浏览器自动化)
- 58: 岗位搜索/详情/投递接口(当前只有登录与个人中心)
- 智联: 带有结果的搜索(换城市/关键词), 岗位详情, 投递
- 鱼泡: 找活岗位列表/详情/联系
- 51job: 投递接口、在线简历接口、登录态下的 token 刷新
建议用浏览器登录后各平台实际操作一遍: 搜索 -> 点详情 -> 投递/打招呼, 再导出抓包。

## 7. 分阶段交付(交给 DeepSeek 实现)
- P0(1-2 天): 项目骨架 + 数据模型 + 51job 适配器(search/detail) + 岗位库 + 命令行。
- P1: 画像/技能库 + 匹配引擎 + Web 看板。
- P2: 简历工坊(JD 技能抽取 + 定制简历 PDF)。
- P3: 智联、鱼泡适配器(补抓后)。
- P4: Boss/58 适配器(需处理签名与风控)。
- P5: 受控投递、通知、定时托管、报告。

## 8. 风险与约束
- 签名/风控: Boss(__zp_stoken__、易盾)、各平台极验/验证码。需浏览器自动化兜底,遇验证码暂停并通知人工。
- 频率限制: 每平台独立限速+随机间隔, 每日投递上限, 避免封号。
- 平台条款: 自动化操作可能违反各平台使用条款, 有账号受限风险, 默认半自动并保留人工确认。
- 凭证安全: protocols/ 内的抓包含真实 Cookie/Token, 不要提交到 git、不要外发; 入库必须加密, 用后建议更换密码/重新登录失效旧 token。
- 简历真实性: 定制简历只重组与改写真实经历, 不虚构。
