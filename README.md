# JobHunting

求职岗位嗅探 → 综合排序 → 定制简历 → Web 看板，一条本地流水线。

- 适配器按平台抓取岗位（当前实现 `job51`，其余平台为占位）
- 综合分 = 0.5×技能覆盖 + 0.2×薪资契合 + 0.15×城市/学历/年限 + 0.15×HR 活跃与公司规模
- 简历只使用库内已有的技能与经历，LLM 仅改写措辞，改写结果会做技能/数字校验，越界即回退
- 凭证用 Fernet 加密后存 SQLite，密钥来自环境变量 `JH_KEY`

## 安装

需要 Python 3.10+（3.10 缺少 `tomllib`，已回退到 `tomli`）。

```powershell
cd E:\ZProject\JobHunting
py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install -r requirements.txt
```

运行测试（不联网，全部走 `httpx.MockTransport` 与内存库）：

```powershell
py -X utf8 -m pytest -q tests
```

## 配置

复制示例配置后按需修改：

```powershell
Copy-Item config.example.toml config.toml
```

`config.toml` 主要字段：

| 段 | 字段 | 说明 |
| --- | --- | --- |
| 根 | `db_path` | SQLite 路径，默认 `jobhunt.db` |
| `[llm]` | `url` / `model` / `fallback_model` / `timeout` | OpenAI 兼容接口，默认指向本地 magpie |
| `[scheduler]` | `sniff_interval_minutes` | 周期嗅探间隔（分钟） |
| `[scheduler]` | `throttle_min_interval` / `throttle_jitter` | 请求最小间隔与随机抖动（秒） |
| `[network]` | `user_agent` / `request_timeout` | 请求头与超时 |

加密密钥**不要**写进配置文件，用环境变量：

```powershell
# 生成一次并妥善保存
py -X utf8 -c "from jobhunt.vault import generate_key; print(generate_key())"
$env:JH_KEY = "<上一步输出的密钥>"
```

## 用法

所有子命令通用两个全局参数（放在子命令**之前**）：`--config <toml>`、`--db <sqlite 路径>`。

### sniff — 按意向嗅探并入库

```powershell
# 单平台一次
py -X utf8 -m jobhunt.cli sniff --platform job51 --keyword Python --city 上海

# 多平台、多页
py -X utf8 -m jobhunt.cli sniff --platform job51 --platform zhipin --max-pages 3

# 使用库内 intents 表的关键词/城市组合，每 30 分钟一轮，共 4 轮
py -X utf8 -m jobhunt.cli sniff --use-intents --rounds 4 --interval-minutes 30

# 机读输出
py -X utf8 -m jobhunt.cli sniff --platform job51 --json
```

遇到验证码/403/429 时，该平台会被暂停并在后续轮次跳过，其他平台继续；日志里会显示「已暂停」与原因。

### rank — 对库内岗位按综合分排序

```powershell
py -X utf8 -m jobhunt.cli rank --city 上海 --salary-min 15000 --limit 20
py -X utf8 -m jobhunt.cli rank --intent-id 1 --experience-years 3 --json
py -X utf8 -m jobhunt.cli rank --no-filter          # 不做硬条件过滤，只看分数
```

### resume — 为指定岗位生成定制简历

```powershell
py -X utf8 -m jobhunt.cli resume --platform job51 --job-id 100001
py -X utf8 -m jobhunt.cli resume --platform job51 --job-id 100001 `
    --out resumes/custom.md --use-llm --docx
```

默认输出 `resumes/<platform>_<job_id>.md`，同时写入 `resume_versions` 表。`--docx` 需要 `python-docx`，未安装时自动跳过。若 LLM 不可用或改写校验不通过，会自动回退为未改写版本并在输出里提示「回退原因」。

### serve — 启动 Web 看板

```powershell
py -X utf8 -m jobhunt.cli serve --host 127.0.0.1 --port 8000
py -X utf8 -m jobhunt.cli serve --reload
```

`serve` 以 `factory` 模式加载 `jobhunt.web.app:create_app`，Web 模块在真正启动时才导入。

### 模块入口

```powershell
py -X utf8 -m jobhunt rank --limit 5
```

## 目录结构

```
jobhunt/
  models.py     数据模型与薪资归一化
  db.py         SQLite 建表与 CRUD
  config.py     config.toml 读取
  vault.py      Fernet 凭证加密
  adapters/     平台适配器（job51 + 占位）
  match/        硬条件过滤、技能抽取、综合打分
  resume/       简历选条目/改写/校验/DOCX
  web/          FastAPI 看板
  cli.py        sniff | rank | resume | serve
  scheduler.py  周期嗅探 + 限速 + 验证码暂停
tests/          全部离线测试
```

## 安全注意事项

1. **凭证加密**：账号 Cookie/Token 只以 Fernet 密文形式存进 `accounts.cred_blob`，明文密钥仅存在于环境变量 `JH_KEY`。不要提交 `.env`、`config.toml` 或任何含密钥的文件；换机器时重新生成密钥（旧密文将无法解密）。
2. **不要提交抓包文件**：`protocols/` 等目录下的 HAR、浏览器导出 JSON、截图可能包含真实 Cookie、Token、手机号、身份证号。这些内容不要进入版本库、不要贴进 issue、不要写进测试 fixture。测试数据必须是手工构造的脱敏样例。
3. **数据库与简历产物**：`jobhunt.db`、`resumes/` 含个人求职信息与投递记录，加入 `.gitignore`。
4. **抓取频率**：遵守各平台条款与 `robots.txt`，保持 `throttle_min_interval` 默认 1.5s 以上；触发风控时让调度器暂停该平台，不要用多账号轮换绕过。
5. **LLM 出口**：`[llm].url` 默认是本机服务；如改为外部地址，简历正文与 JD 会离开本机，请自行评估。
6. **只投递自己看过的岗位**：`rank` 的分数是辅助排序，不是投递许可。
