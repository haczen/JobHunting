# 账号托管与多账号聚合设计

目标: 在本平台登录一次 -> 自动保活 -> 通过统一入口使用 5 个平台的功能 -> 每个平台支持多账号。

## 1. 托管登录 (Login Once)
流程:
1. 控制台点 "添加账号" 选平台、起别名(如 boss-主号)。
2. 系统在本机拉起一个有界面的浏览器窗口(Playwright, 每个账号独立的 persistent profile 目录), 打开该平台登录页。
3. 用户自己完成登录(扫码/短信/密码/验证码/滑块全部手动, 系统不自动破解)。
4. 系统轮询登录成功标志(每平台定义一组关键 Cookie 或某个用户信息接口返回 200), 成功后导出: cookies + localStorage + User-Agent + 设备/指纹相关 Cookie + 出口代理配置。
5. 整包经 vault 加密落库, 窗口关闭, 账号状态置为 active。
备选导入: 支持粘贴抓包里的 Cookie/Token 导入(临时方案, 无浏览器 profile, 保活能力较弱)。
关键约束: 同一账号始终使用同一 UA、同一设备指纹、同一出口 IP(可给账号配专属代理), 避免异地/异设备触发风控。

## 1.5 协议优先, obscura 兜底 (取代第 1 节的 Playwright 方案, 以本节为准)
原则: 能用纯 HTTP 协议完成的一律走协议; 只有协议跑不通(需要页面 JS 生成签名/令牌)时才启用 obscura。不使用 Playwright 自带 Chromium。

### 登录 (纯协议, 不依赖浏览器)
- 扫码登录: 控制台请求平台的二维码接口, 展示二维码, 用户用手机 App 扫码确认, 后端轮询状态直到成功。抓包中已见: 58 的 passport.58.com/keepalive/qrcode/imgurl 与 qrcode/img; 其余平台的扫码接口待补抓。
- 短信登录: 控制台输入手机号 -> 协议发起短信 -> 用户填验证码。抓包中已见: 智联 passport.zhaopin.com/v4/sms/init, 58 passport.58.com/58/mobile/init, Boss zppassport/login/phoneByWy。
- 人机验证 (极验/网易易盾): 把挑战交给用户本人在控制台里完成, 系统不自动破解; 验证结果回传后继续协议流程。
- 登录成功后系统接管 Cookie/Token/设备标识, 加密入库。

### obscura 的定位 (仅登录之后, 仅在协议无法续期时)
- 版本参考: v0.2.8 (2026-11-30), Windows 包 obscura-x86_64-windows.zip(非 stealth), 同目录需保留 obscura 与 obscura-worker 及运行库 DLL; 下载后用 SHA256SUMS 校验。
- 它是无头的, 不提供窗口, 所以不能用来让用户登录。
- 调用方式: 本机拉起 `obscura serve --port <随机端口>`, 仅监听 127.0.0.1, 通过 CDP 连接:
  1. Network.setUserAgentOverride 设成该账号固定 UA
  2. Network.setCookies 注入 vault 里的 Cookie
  3. 导航到平台页面, 等页面脚本刷新令牌(如 Boss 的 __zp_stoken__)
  4. Network.getCookies 取回新 Cookie, 写回 vault, 关闭实例
- 默认不开 --stealth: 它每个会话随机化指纹, 与 "每账号固定 UA/指纹/出口 IP" 冲突; 只有实测被拦截且确认不影响登录态时才逐平台开启。
- 每次续期用一次性实例, 不常驻; 每账号串行, 并加频率上限。
- 待验证 (必须先做 spike, 再决定是否依赖): obscura 能否跑通 Boss 的 __zp_stoken__ 生成脚本并产出平台接受的值; 能否通过各平台页面的前置检测。验证失败则该平台降级为"令牌失效时通知用户重新登录"。
- 备选: 官方也提供 `obscura mcp` 的 MCP 服务, 但账号模块用 CDP 更可控, 不走 MCP。

## 1.6 多种登录方式 (添加账号时自选, 取代 1.5 里只有扫码的写法)
每个平台的适配器声明 `login_methods()`, 控制台只展示该平台已实现的方式, 未实现的灰显并注明"需补抓"。同一账号可以换方式重新登录, 登录方式不影响账号身份。

### 方式清单
1. 短信验证码: 输入手机号 -> 协议发短信 -> 填验证码。
2. 账号密码: 输入账号密码, 按平台要求先取公钥再加密提交(抓包里见到 58 的 /58/rsa、智联的 /common/getEncryptKey)。默认不保存密码, 只有你勾选"允许自动重新登录"才加密存入保险箱。
3. 扫码登录: 平台 App 扫码确认(含微信/QQ 等第三方授权登录, 若平台提供)。
4. 导入登录态: 粘贴 Cookie/Token, 或从抓包文件(HAR/JSON)里选取一个会话导入。导入时只提取登录相关字段, 其余丢弃。适合已经在浏览器里登录过、不想再登一次的情况。
5. 浏览器接力: 你在自己平时用的浏览器里登录, 再用导出脚本/书签把登录态发给本机服务。这一方式不依赖 obscura, 也不需要平台的任何登录接口。

### 各平台当前可行性 (按抓包, "待补抓"表示还没看到接口)
| 平台 | 短信 | 密码 | 扫码 | 导入登录态 |
|---|---|---|---|---|
| Boss直聘 | 已见 phoneByWy | 待补抓 | 待补抓 | 可用 |
| 智联 | 已见 sms/init | 已见加密公钥接口, 提交接口待补抓 | 待补抓 | 可用 |
| 51job | 已见 login.php(POST, 登录类型待确认) | 同左, 待确认 | 待补抓 | 可用 (极验走 vapi.51job.com/open.php, 令牌 oauth.51job.com/ajax/get_token.php) |
| 58同城 | 已见 mobile/init | 已见 /58/rsa, 提交接口待补抓 | 已见二维码接口 | 可用 |
| 鱼泡 | 已见 verifyCode/loginIgnore/send + login/codeLoginWithSlider(极验 gcaptcha4) | 待补抓 | 已见 login/app/qrCodeV2、mini/sunCodeV2、miniSunCodeLogin | 可用 (另有 login/sso、setCookie) |
结论: 现在每个平台都能用"导入登录态"先跑起来, 其余方式按补抓进度逐个开放。

### 统一流程接口 (登录模块只认这套, 平台差异封装在适配器里)
- `login_methods() -> list[LoginMethod]`: 声明支持的方式和所需输入字段。
- `login_start(method, params) -> LoginChallenge`: 发起(发短信/取二维码/取公钥), 返回挑战 id 和前端要渲染的内容。
- `login_submit(challenge_id, user_input) -> LoginStatus`: 提交验证码/密码/人机验证结果。
- `login_poll(challenge_id) -> LoginStatus`: 扫码方式轮询。
- LoginStatus: pending / need_captcha(附挑战数据, 交给你本人完成) / need_input / success / failed(附原因)。
- 成功后统一走 vault 加密入库, 再触发一次心跳确认登录态有效。

### 约束
- 极验、易盾等人机验证一律交给你本人完成, 系统不自动破解。
- 短信发送带冷却和每日次数上限, 避免被平台判为骚扰。
- 密码、验证码不写日志, 不发给任何大模型。

## 2. 账号模型
Account: id, platform, alias, status, credential(加密: cookies/tokens/headers/ua/proxy/profile_dir), health_score, daily_quota{search,detail,greet,apply}, used_today, last_ok, last_check, expires_hint, tags[]
status: active / expiring(即将失效) / need_login(需重新登录) / captcha(被验证码拦截, 暂停) / limited(被平台限制) / disabled(用户停用)

各平台登录态载体(来自抓包, 仅字段名):
- Boss直聘: Cookie wt2/__zp_stoken__/zp_at/bst + 请求头 zp_token, token, traceId。__zp_stoken__ 由页面 JS 生成, 需浏览器环境刷新。
- 智联: Cookie at/rt/c_user_id/x-zp-client-id/x-zp-device-sn + 请求头 x-zp-*; 请求体里带 at/rt。
- 51job: Cookie 51job/guid/ps/slife + URL 参数 api_key/timestamp; 登录后有 usertoken(open.php 签名请求)。
- 58同城: Cookie PPU/58uname/id58/passportAccount/58cooper 等。
- 鱼泡: 请求头 token + Cookie TOKEN/USERID/ROLE/current_identity。

## 3. 保活 (Keepalive) 四层
L1 轻量心跳: 每账号每 20-40 分钟(随机抖动)调用一个只读的登录态接口, 模拟正常使用, 并把响应里的 Set-Cookie 回写 vault。接口(抓包中已见):
- Boss: GET /wapi/zpuser/wap/getUserInfo.json, /wapi/zpchat/notify/setting/get
- 智联: GET fe-api.zhaopin.com/c/i/user/detail, cgate.zhaopin.com/feedback/notify/countUnread
- 51job: GET cupid.51job.com/open/user-setting/user-info, /open/vip/info
- 58: GET message.58.com/api/msgcount, my.58.com/webpart/userbasicinfo
- 鱼泡: POST yupao-prod.yupaowang.com/account/v2/userBase/userCenter
L2 令牌续期: 平台有刷新机制的走刷新(Boss zppassport/set/zpToken、51job oauth get_token、智联 rt 换 at 等, 具体流程待补抓确认), 在快过期前主动换新。
L3 浏览器续期: 需要 JS 生成签名/令牌的(如 Boss 的 __zp_stoken__), 用该账号的 persistent profile 无头打开平台页面一次, 让页面自己刷新令牌, 再导出回写。
L4 失效处理: 心跳返回未登录/401/跳登录页 => 状态 need_login, 暂停该账号所有任务, 通过 QQ 通知并在控制台高亮, 点 "重新登录" 回到第 1 节流程。
保活不做的事: 不自动过验证码; 遇到验证码状态置 captcha 并通知; 心跳频率不超过正常浏览水平。

## 4. 账号池与统一调用
SessionPool:
- `with pool.lease(platform, purpose, prefer=None) as sess:` 取一个可用会话, 内部完成选号、配额扣减、限速、用后归还。
- 选号策略: 按健康分和剩余配额; 有粘性规则(同一岗位/同一 HR 会话尽量用同一账号); 排除 need_login/captcha/limited。
- 单账号串行 + 随机间隔, 多账号可并行; 每平台全局并发上限。
适配器改造: PlatformAdapter 不再自己持有凭证, 构造时接收 session(含 httpx client、headers、cookies 回写钩子)。

统一能力矩阵(同一接口, 路由到各平台适配器):
- search / detail: 一个搜索可对所有平台所有账号并发, 结果合并去重。
- me(): 我的在线简历/求职意向。
- inbox(): 汇总各平台各账号的消息, 统一收件箱。
- greet / apply / push_resume: 指定账号或让系统选号。
- 每个平台实现了哪些能力在 capabilities() 里声明, 缺失能力界面灰显而不是报错。

## 5. 数据表
- accounts(扩展): + alias, health_score, daily_quota_json, used_today, proxy, ua, tags_json, last_ok
- account_sessions: account_id, cred_blob(加密), rev, updated_at (每次保活回写新增版本, 保留最近 N 版以便回滚)
- keepalive_log: account_id, ts, layer(L1-L4), ok, http_status, note
- account_events: account_id, ts, kind(login/refresh/expired/captcha/limited), detail

## 6. 控制台页面(账号页)
- 账号卡片: 平台图标、别名、状态灯、健康分、今日用量、距上次保活时间。
- 操作: 添加(托管登录)、重新登录、立即保活、暂停/恢复、改配额、设代理、删除。
- 保活时间线与告警; 全局 "一键暂停所有自动动作" 开关。

## 7. 安全与合规
- 凭证只存本机, vault 用 JH_KEY 加密; API 永远不返回凭证内容, 只返回状态。
- 发给任何大模型的内容不含 Cookie/Token/手机号。
- 每个自动动作写审计日志, 可追溯。
- 平台条款多禁止自动化; 多账号轮换不是规避封号的手段, 默认限速保守, 默认半自动。
- 之前抓包文件含真实凭证: 导入后建议删除原文件并在平台上退出登录/改密码使旧凭证失效。

## 8. 实现拆分 (交给 DeepSeek 子代理, 各自独占文件)
- ACCT-CORE: jobhunt/accounts/{models.py, store.py, pool.py, health.py} + tests/test_acct_core_*.py
- ACCT-LOGIN: jobhunt/accounts/login/(纯协议登录流程: 短信/扫码/密码, 每平台一个模块, 统一 login_start/login_submit/login_poll 接口; 极验/易盾交还用户本人完成) + tests(httpx.MockTransport, 不联网)。浏览器仅在令牌续期时用 obscura 兜底, 不用 Playwright
- ACCT-KEEP: jobhunt/accounts/keepalive.py(L1/L2/L4 调度, L3 钩子接口) + 各平台心跳配置 platforms.py + tests(MockTransport)
- ACCT-WEB: 账号页 API 与页面(在现有 WEB 完成后做)
- 依赖: 先等当前 WEB/CLI 子代理完成, 再改适配器接口接入 pool。

## 9. 分期
- A0: 账号模型 + 加密存储 + 导入 Cookie + 账号池 + L1 心跳(先覆盖 51job、智联、鱼泡、Boss、58 的只读接口)。
- A1: 托管登录(浏览器) + 重新登录流程 + QQ 失效通知。
- A2: L2/L3 续期(需补抓各平台刷新流程)。
- A3: 统一收件箱、跨账号聚合搜索、配额与粘性策略。
- A4: 账号页完整 UI、审计、全局暂停。

## 待你确认
1. (已定) 纯协议优先, 浏览器仅用 obscura 兜底; 是否同意我先下载 obscura 做 Boss 的 __zp_stoken__ 续期 spike?
2. 每个账号是否需要独立代理/IP? 没有的话默认全部走本机出口。
3. 同一平台你大概会放几个账号?(影响配额和调度默认值)
