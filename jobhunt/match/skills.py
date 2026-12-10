"""从 JD 文本中抽取技能词.

策略:

* 内置一份常见技能词表 (IT / 数据 / 办公 / 服务), 每个技能带若干别名;
* 别名按长度倒序做正则匹配 (先长后短, 已命中的位置用空格遮蔽, 避免
  ``java`` 命中 ``javascript`` 这类子串问题);
* 所有结果统一规范成小写 canonical 名, 返回 ``set[str]``.

不依赖任何网络或 LLM, 纯词表 + 正则, 结果稳定可测.
"""

from __future__ import annotations

import re
from functools import lru_cache

#: 技能词表: canonical 名 -> 别名列表 (别名可以是大写/中文/带符号).
#: canonical 名一律小写.
SKILL_VOCAB: dict[str, tuple[str, ...]] = {
    # 语言
    "python": ("python", "python3", "py3"),
    "java": ("java", "java8", "java11", "java17"),
    "javascript": ("javascript", "js", "es6", "ecmascript"),
    "typescript": ("typescript", "ts"),
    "go": ("golang", "go"),
    "rust": ("rust",),
    "c": ("c",),
    "c++": ("c++", "cpp"),
    "c#": ("c#", "csharp"),
    "php": ("php",),
    "ruby": ("ruby",),
    "kotlin": ("kotlin",),
    "swift": ("swift",),
    "scala": ("scala",),
    "sql": ("sql",),
    "shell": ("shell", "bash", "shell脚本"),
    "matlab": ("matlab",),
    "r": ("r", "r语言"),
    # 前端
    "html": ("html", "html5"),
    "css": ("css", "css3"),
    "react": ("react", "react.js", "reactjs"),
    "vue": ("vue", "vue.js", "vuejs", "vue2", "vue3"),
    "angular": ("angular", "angularjs"),
    "webpack": ("webpack",),
    "vite": ("vite",),
    "jquery": ("jquery",),
    # 后端 / 框架
    "django": ("django",),
    "flask": ("flask",),
    "fastapi": ("fastapi",),
    "spring": ("spring", "springboot", "spring boot", "spring cloud"),
    "node.js": ("node.js", "nodejs", "node"),
    "asp.net": ("asp.net", "dotnet", ".net"),
    "mysql": ("mysql",),
    "postgresql": ("postgresql", "postgres", "pgsql"),
    "oracle": ("oracle",),
    "sqlserver": ("sqlserver", "sql server", "mssql"),
    "mongodb": ("mongodb", "mongo"),
    "redis": ("redis",),
    "elasticsearch": ("elasticsearch", "es搜索", "elastic search"),
    "kafka": ("kafka",),
    "rabbitmq": ("rabbitmq",),
    "hadoop": ("hadoop",),
    "spark": ("spark",),
    "flink": ("flink",),
    "hive": ("hive",),
    "clickhouse": ("clickhouse",),
    # 运维 / 云
    "docker": ("docker", "容器化"),
    "kubernetes": ("kubernetes", "k8s"),
    "linux": ("linux", "centos", "ubuntu"),
    "nginx": ("nginx",),
    "jenkins": ("jenkins",),
    "git": ("git", "github", "gitlab"),
    "ci/cd": ("ci/cd", "cicd", "持续集成", "持续交付"),
    "aws": ("aws", "亚马逊云"),
    "azure": ("azure",),
    "阿里云": ("阿里云", "aliyun"),
    "腾讯云": ("腾讯云",),
    # 数据 / 算法
    "pandas": ("pandas",),
    "numpy": ("numpy",),
    "pytorch": ("pytorch",),
    "tensorflow": ("tensorflow", "tf"),
    "sklearn": ("sklearn", "scikit-learn"),
    "机器学习": ("机器学习", "machine learning", "ml"),
    "深度学习": ("深度学习", "deep learning", "dl"),
    "nlp": ("nlp", "自然语言处理"),
    "cv": ("计算机视觉", "computer vision"),
    "llm": ("llm", "大模型", "大语言模型"),
    "数据分析": ("数据分析", "data analysis"),
    "数据挖掘": ("数据挖掘", "data mining"),
    "etl": ("etl",),
    "爬虫": ("爬虫", "web scraping", "scrapy"),
    # 测试
    "pytest": ("pytest",),
    "unittest": ("unittest",),
    "selenium": ("selenium",),
    "自动化测试": ("自动化测试", "automation testing"),
    "接口测试": ("接口测试", "api testing", "postman"),
    "性能测试": ("性能测试", "jmeter", "loadrunner"),
    # 产品 / 设计
    "axure": ("axure",),
    "figma": ("figma",),
    "sketch": ("sketch",),
    "photoshop": ("photoshop", "ps修图"),
    "ui设计": ("ui设计", "ui设计", "交互设计", "ux"),
    "prd": ("prd", "需求文档"),
    "原型设计": ("原型设计", "原型图"),
    # 办公 / 通用
    "excel": ("excel",),
    "word": ("word",),
    "ppt": ("ppt", "powerpoint"),
    "wps": ("wps",),
    "sql分析": ("sql分析",),
    "项目管理": ("项目管理", "project management", "pmp"),
    "敏捷": ("敏捷", "agile", "scrum"),
    "沟通能力": ("沟通能力", "沟通", "communication"),
    "团队协作": ("团队协作", "团队合作", "teamwork"),
    "英语": ("英语", "english", "cet-4", "cet4", "cet-6", "cet6"),
    "日语": ("日语", "japanese", "n1", "n2"),
    "销售": ("销售", "sales"),
    "客服": ("客服", "customer service"),
    "运营": ("运营", "operation"),
    "文案": ("文案", "copywriting"),
    "新媒体": ("新媒体", "公众号", "小红书"),
    "剪辑": ("剪辑", "premiere", "剪映"),
    "拍摄": ("拍摄", "摄影"),
    "驾驶": ("驾驶", "c1驾照", "驾照"),
    "会计": ("会计", "accounting"),
    "财务": ("财务", "finance"),
    "法务": ("法务", "legal"),
    "人力资源": ("人力资源", "hr", "招聘"),
    "供应链": ("供应链", "supply chain"),
    "物流": ("物流", "logistics"),
    "电商": ("电商", "电子商务", "e-commerce"),
}

#: 反向别名索引: 小写别名 -> canonical 名.
_ALIAS_TO_CANONICAL: dict[str, str] = {}
for _canonical, _aliases in SKILL_VOCAB.items():
    _ALIAS_TO_CANONICAL[_canonical.lower()] = _canonical
    for _alias in _aliases:
        _ALIAS_TO_CANONICAL[_alias.lower()] = _canonical

#: 匹配 ASCII 别名时使用的"词边界" (中文/符号都算边界).
_ASCII_BOUNDARY = r"[a-z0-9+#.]"


def normalize_skill(name: str) -> str:
    """把任意写法的技能名规范成小写 canonical 名.

    词表里没有的写法原样小写返回 (去首尾空白).
    """
    key = (name or "").strip().lower()
    if not key:
        return ""
    return _ALIAS_TO_CANONICAL.get(key, key)


@lru_cache(maxsize=1)
def _compile_patterns() -> tuple[tuple[str, re.Pattern[str]], ...]:
    """把所有别名编译成 (canonical, 正则) 列表, 按别名长度倒序."""
    entries: list[tuple[str, str]] = []
    for canonical, aliases in SKILL_VOCAB.items():
        entries.append((canonical, canonical))
        for alias in aliases:
            entries.append((canonical, alias))
    # 去重 (同一个 canonical + alias 只保留一次), 再按长度倒序
    seen: set[tuple[str, str]] = set()
    unique: list[tuple[str, str]] = []
    for canonical, alias in entries:
        pair = (canonical, alias.lower())
        if pair in seen or not alias.strip():
            continue
        seen.add(pair)
        unique.append((canonical, alias))
    unique.sort(key=lambda x: len(x[1]), reverse=True)

    compiled: list[tuple[str, re.Pattern[str]]] = []
    for canonical, alias in unique:
        body = re.escape(alias.lower())
        # 别名首尾都是 ASCII 字母数字时, 加负向边界, 避免 "go" 命中 "google"
        if re.match(r"[a-z0-9]", alias.lower()[0]):
            body = rf"(?<!{_ASCII_BOUNDARY})" + body
        if re.match(r"[a-z0-9]", alias.lower()[-1]):
            body = body + rf"(?!{_ASCII_BOUNDARY})"
        compiled.append((canonical, re.compile(body, re.IGNORECASE)))
    return tuple(compiled)


def extract_skills(text: str | None) -> set[str]:
    """从 JD 文本中抽取技能词, 返回小写 canonical 名集合.

    例::

        >>> extract_skills("熟悉 Python 与 MySQL, 了解 Docker")
        {'python', 'mysql', 'docker'}

    空文本返回空集合. 不联网, 纯词表 + 正则.
    """
    if not text:
        return set()
    haystack = str(text).lower()
    if not haystack.strip():
        return set()

    hits: set[str] = set()
    for canonical, pattern in _compile_patterns():
        if canonical in hits:
            continue
        if pattern.search(haystack):
            hits.add(canonical)
    return hits


def extract_required_skills(job: object) -> set[str]:
    """从职位对象 (``Job`` / ``JobRaw``) 抽取它要求的技能集合.

    合并 ``jd_text`` / ``title`` / ``tags`` 三处文本.
    """
    parts: list[str] = []
    for attr in ("jd_text", "title"):
        value = getattr(job, attr, "") or ""
        if isinstance(value, str):
            parts.append(value)
    tags = getattr(job, "tags", None) or []
    for tag in tags:
        parts.append(str(tag))
    return extract_skills("\n".join(parts))
