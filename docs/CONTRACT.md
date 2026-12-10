# JobHunting 接口契约 (所有 DeepSeek 工人必须遵守)

技术栈: Python 3.11+, SQLite(标准库 sqlite3), httpx, FastAPI + uvicorn, pydantic v2, pytest。不引入其它重依赖。
项目根: E:\ZProject\JobHunting ; 包名 `jobhunt`。

## 1. 目录与文件归属 (只能写自己名下文件,禁止改别人的)
```
jobhunt/
  __init__.py
  models.py          [CORE]   JobRaw / Job / Account / Profile / Application
  db.py              [CORE]   SQLite 封装, 建表, upsert_job, query_jobs
  config.py          [CORE]   读取 config.toml, 默认值
  vault.py           [CORE]   凭证加密存取(Fernet; 密钥来自环境变量 JH_KEY)
  adapters/
    __init__.py      [ADAPTER] 注册表 get_adapter(platform)
    base.py          [ADAPTER] PlatformAdapter 抽象类
    job51.py         [ADAPTER] 51job 实现
    stubs.py         [ADAPTER] zhipin/zhaopin/58/yupao 占位, 抛 NotImplementedError
  match/
    __init__.py      [MATCH]
    filters.py       [MATCH]  硬条件过滤
    skills.py        [MATCH]  从 JD 抽取技能词(词表+正则, LLM 可选)
    scoring.py       [MATCH]  综合打分
  resume/
    __init__.py      [RESUME]
    builder.py       [RESUME] 按 JD 选条目、重排、生成 Markdown/DOCX
    llm.py           [RESUME] 调用 magpie 的薄封装
  web/
    __init__.py      [WEB]
    app.py           [WEB]    FastAPI: /api/jobs /api/profile /api/resume /api/accounts
    static/index.html[WEB]    单页看板(原生 JS, 无构建)
  cli.py             [CLI]    `python -m jobhunt.cli sniff|rank|resume|serve`
  scheduler.py       [CLI]    定时嗅探循环 + 限速
tests/               每个角色写自己模块的 test_*.py 与 fixtures/
```

## 2. 数据模型 (models.py, pydantic v2)
```python
class JobRaw(BaseModel):
    platform: str            # 'job51'|'zhipin'|'zhaopin'|'wuba58'|'yupao'
    job_id: str
    title: str
    company: str
    salary_text: str = ''    # 原文, 如 '120元/天' '8-10K'
    salary_min: int | None = None   # 统一成 元/月
    salary_max: int | None = None
    city: str = ''
    district: str = ''
    experience: str = ''
    degree: str = ''
    tags: list[str] = []
    jd_text: str = ''
    hr_id: str = ''
    hr_name: str = ''
    hr_active: str = ''
    company_size: str = ''
    industry: str = ''
    published_at: str = ''   # ISO
    url: str = ''
    raw: dict = {}           # 平台原始 JSON

class Job(JobRaw):
    fingerprint: str         # sha1(company|title|city|salary_min) 跨平台去重
    first_seen: str; last_seen: str; status: str = 'active'
```
薪资统一: 'X元/天' -> X*22; 'a-bK' -> a*1000..b*1000; 'a-b万' -> a*10000..b*10000(月); 无法解析则 None。

## 3. SQLite 表 (db.py)
- jobs(platform, job_id, fingerprint, title, company, salary_min, salary_max, city, ..., raw_json, first_seen, last_seen, status, PRIMARY KEY(platform,job_id))
- accounts(id, platform, alias, cred_blob, status, last_check)
- profile_skills(id, skill, level, years, evidence)
- profile_items(id, kind('project'|'work'|'edu'), title, body, skills_json, start, end)
- intents(id, keyword, city, salary_min, degree, exclude_companies_json)
- applications(id, platform, job_id, resume_version, status, ts)
- resume_versions(id, platform, job_id, path, md_text, ts)
API: `db.connect(path)`, `db.upsert_job(conn, job)->bool(是否新增)`, `db.query_jobs(conn, **filters)`, 其余 CRUD 以 `add_/list_/get_` 命名。

## 4. 适配器接口 (adapters/base.py)
```python
class PlatformAdapter(ABC):
    platform: str
    def __init__(self, credential: dict | None, client: httpx.Client | None = None): ...
    @abstractmethod
    def search(self, keyword: str, city: str = '', page: int = 1, page_size: int = 50) -> list[JobRaw]: ...
    def detail(self, job_id: str) -> JobRaw: raise NotImplementedError
    def session_check(self) -> bool: return False
    def greet(self, job_id: str, text: str) -> bool: raise NotImplementedError
```
限速: 适配器内部 `self._throttle()` 每次请求间隔 >= 1.5s + 随机 0-1s; 遇到 403/验证码响应抛 `CaptchaRequired`, 调度器据此暂停该平台并通知。

## 5. 51job 适配器规格 (已由抓包验证; 以下为脱敏结构)
- 搜索/推荐: GET https://cupid.51job.com/open/noauth/recommend/web
  query: api_key=51job & timestamp=<unix秒> & intentionId=<数字> & pageSize=50 & pageNum=1 & type=recommend
  响应: {status:'1', message:'成功', resultbody:{jobList:{items:[...], totalCount:int}}}
- items 字段: jobId, jobName, jobTags[], jobAreaString, provideSalaryString, issueDateString, workYearString, degreeString, industryType1Str, companyName, fullCompanyName, companySizeString, companyTypeString, hrUid, hrName, hrPosition, hrIsOnline, encCoId
- HR 名片: GET https://cupid.51job.com/open/noauth/hr/card/{hrUid}?api_key=51job&timestamp=..&schemeFrom=pc_myjobhr_app&jobId=..
  响应 resultbody.hrInfoVO: {hrName, hrPosition, activeStatus, hrTags}
- 请求头: 常规浏览器 UA + Referer https://we.51job.com/ ; 该组接口为 noauth, 凭证可空。
- 映射: jobId->job_id, jobName->title, companyName->company, provideSalaryString->salary_text, jobAreaString->city, workYearString->experience, degreeString->degree, jobTags->tags, hrUid->hr_id, hrName->hr_name, 整个 item->raw。url=https://jobs.51job.com/all/{jobId}.html
- 测试必须基于 tests/fixtures/job51_recommend.json (由 TEAM 根据上述结构手工构造 3 条样例), 不得联网。

## 6. 匹配与简历约束
- 综合分 0-100 = 0.5*技能覆盖 + 0.2*薪资契合 + 0.15*城市/学历/年限 + 0.15*HR 活跃与公司规模; 返回 {score, hit_skills, missing_skills, reasons[]}。
- 简历: 只允许使用 profile_items/profile_skills 里已有的真实内容; 对每条 JD 选相关度最高的条目并按相关度重排, LLM 只改写措辞, 严禁新增不存在的技能/经历/公司/数字。生成后做校验: 简历出现的技能词必须全部在 profile_skills 内, 否则回退为未改写版本。
- LLM 调用: POST http://127.0.0.1:3425/v1/chat/completions (OpenAI 兼容), model 默认 group/deepseek-v4.1-flash, 备用 deepseek/deepseek-v4.1-flash; 超时 90s, 失败重试 2 次后换备用。

## 7. 通用工程要求
- 全部函数加类型标注, 公共函数写 docstring; 不得出现真实 Cookie/Token/手机号/身份证。
- 每个模块配 pytest, `pytest -q` 必须全绿; 不联网, 网络用 httpx.MockTransport。
- 输出格式(给编排器解析): 每个文件用
  ```file:相对路径\n<内容>\n```
  一个代码块一个文件, 不要输出其它多余说明。
