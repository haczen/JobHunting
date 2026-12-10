"""按 JD 选取并重排简历条目, 生成 Markdown, 可选导出 DOCX.

核心约束:

* 只使用 ``profile.skills`` / ``profile.items`` 中已有的真实内容;
* LLM 只改写措辞, 不允许新增技能、经历、公司或数字;
* 改写后做校验, 出现 ``profile_skills`` 之外的技能词则回退未改写版本.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence

from ..models import Job, JobRaw, Profile, ProfileItem, ProfileSkill
from .llm import chat as default_chat

JobLike = JobRaw | Job
ChatFn = Callable[[list[dict[str, str]]], str]

#: 用于校验"是否出现了新技能"的常见技能词表.
SKILL_VOCAB: tuple[str, ...] = (
    "Python",
    "Java",
    "Go",
    "Rust",
    "C++",
    "C#",
    ".NET",
    "JavaScript",
    "TypeScript",
    "React",
    "Vue",
    "Angular",
    "Node.js",
    "Django",
    "Flask",
    "FastAPI",
    "Spring",
    "Spring Boot",
    "MySQL",
    "PostgreSQL",
    "SQLite",
    "Redis",
    "MongoDB",
    "SQL",
    "Docker",
    "Kubernetes",
    "K8s",
    "Linux",
    "Git",
    "Nginx",
    "Kafka",
    "Spark",
    "Hadoop",
    "Airflow",
    "Celery",
    "Pandas",
    "NumPy",
    "PyTorch",
    "TensorFlow",
    "Scikit-learn",
    "HTML",
    "CSS",
    "REST",
    "gRPC",
    "AWS",
    "机器学习",
    "深度学习",
    "数据分析",
    "数据挖掘",
    "爬虫",
    "微服务",
    "分布式",
    "高并发",
    "算法",
    "自然语言处理",
    "大模型",
    "LLM",
    "NLP",
    "阿里云",
    "腾讯云",
)

_ALIASES: dict[str, str] = {
    "k8s": "kubernetes",
    "golang": "go",
    "js": "javascript",
    "ts": "typescript",
    "spring boot": "spring",
    "springboot": "spring",
    "nodejs": "node.js",
    "node": "node.js",
    "postgres": "postgresql",
    "sklearn": "scikit-learn",
}

_PATTERN_CACHE: dict[str, re.Pattern[str]] = {}

_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9+#.]*")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
_YEAR_RE = re.compile(r"(19|20)\d{2}")
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")

_KIND_ORDER = {"work": 0, "project": 1, "edu": 2}
_KIND_HEADING = (("work", "工作经历"), ("project", "项目经历"), ("edu", "教育经历"))


def normalize_skill(name: str) -> str:
    """技能名归一化: 去空白、转小写并处理常见别名."""
    normalized = re.sub(r"\s+", " ", str(name or "").strip().lower())
    normalized = normalized.replace("／", "/")
    return _ALIASES.get(normalized, normalized)


def _skill_pattern(skill: str) -> re.Pattern[str]:
    """构造技能词匹配正则 (英文单词加边界, 避免 Django 命中 Go)."""
    key = skill.strip().lower()
    cached = _PATTERN_CACHE.get(key)
    if cached is not None:
        return cached

    escaped = re.escape(key)
    if re.match(r"^[a-z0-9]", key):
        escaped = r"(?<![a-z0-9+#.])" + escaped
    if re.search(r"[a-z0-9]$", key):
        escaped = escaped + r"(?![a-z0-9+#.])"
    pattern = re.compile(escaped)
    _PATTERN_CACHE[key] = pattern
    return pattern


def _skill_in_text(skill: str, text_lower: str) -> bool:
    """判断技能词是否出现在已转小写的文本中."""
    if not skill.strip():
        return False
    return _skill_pattern(skill).search(text_lower) is not None


def validate_skills(text: str, allowed_skills: Iterable[str]) -> list[str]:
    """返回文本中出现、但不在 ``allowed_skills`` 内的技能词.

    仅检查内置 :data:`SKILL_VOCAB`, 用于捕获 LLM 添加的"新技能".
    """
    allowed = {normalize_skill(s) for s in allowed_skills if str(s).strip()}
    text_lower = text.lower()
    found: list[str] = []
    seen: set[str] = set()
    for skill in SKILL_VOCAB:
        normalized = normalize_skill(skill)
        if normalized in allowed or normalized in seen:
            continue
        if _skill_in_text(skill, text_lower):
            found.append(skill)
            seen.add(normalized)
    return found


def _numbers(text: str) -> set[str]:
    """提取文本中的数字 token (忽略千分位逗号)."""
    return set(_NUMBER_RE.findall(text.replace(",", "")))


def validate_rewrite(
    original: str, rewritten: str, allowed_skills: Iterable[str]
) -> list[str]:
    """校验 LLM 改写结果, 返回问题列表 (空表示通过).

    检查两件事: 没有新增技能词, 没有新增数字.
    """
    problems: list[str] = []
    bad_skills = validate_skills(rewritten, allowed_skills)
    if bad_skills:
        problems.append("出现未授权技能: " + ", ".join(bad_skills))
    extra_numbers = _numbers(rewritten) - _numbers(original)
    if extra_numbers:
        problems.append("出现新增数字: " + ", ".join(sorted(extra_numbers)))
    return problems


def _job_text(job: JobLike | None) -> str:
    """把职位对象拼成用于匹配的纯文本."""
    if job is None:
        return ""
    parts = [
        job.title,
        job.company,
        " ".join(job.tags or []),
        job.jd_text,
        job.experience,
        job.degree,
        job.industry,
    ]
    return "\n".join(p for p in parts if p)


def _tokens(text: str) -> set[str]:
    """轻量分词: 英文单词 + 中文 bigram, 用于计算文本相关度."""
    lowered = text.lower()
    tokens = {w for w in _WORD_RE.findall(lowered) if len(w) >= 2}
    for run in _CJK_RE.findall(lowered):
        if len(run) == 1:
            continue
        if len(run) <= 4:
            tokens.add(run)
        for idx in range(len(run) - 1):
            tokens.add(run[idx : idx + 2])
    return tokens


def _jd_skills(profile: Profile, text: str) -> set[str]:
    """找出 JD 文本中涉及的技能 (词表技能 + 个人技能)."""
    text_lower = text.lower()
    names: set[str] = set()
    for vocab in SKILL_VOCAB:
        if _skill_in_text(vocab, text_lower):
            names.add(normalize_skill(vocab))
    for skill in profile.skills:
        if skill.skill and _skill_in_text(skill.skill, text_lower):
            names.add(normalize_skill(skill.skill))
    return names


def _year(text: str) -> int | None:
    """从日期文本中取第一个年份."""
    match = _YEAR_RE.search(text or "")
    return int(match.group(0)) if match else None


def score_item(
    item: ProfileItem,
    jd_skills: set[str],
    jd_tokens: set[str],
    profile_skills: Sequence[ProfileSkill],
) -> float:
    """计算单条经历与目标 JD 的相关度分数."""
    item_skills = {
        normalize_skill(s) for s in item.skills if s and str(s).strip()
    }
    score = 3.0 * len(item_skills & jd_skills)

    text_lower = f"{item.title}\n{item.body}".lower()
    for skill in profile_skills:
        name = normalize_skill(skill.skill)
        if name and name in jd_skills and name not in item_skills:
            if _skill_in_text(skill.skill, text_lower):
                score += 1.0

    overlap = len(_tokens(f"{item.title} {item.body}") & jd_tokens)
    score += min(4.0, 0.05 * overlap)

    year = _year(item.end) or _year(item.start)
    if year is not None:
        score += max(0.0, min(1.0, (year - 2015) / 10.0)) * 0.5
    return score


def select_items(
    profile: Profile,
    job: JobLike | None = None,
    *,
    max_items: int = 6,
    extra_jd_text: str = "",
) -> list[ProfileItem]:
    """按 JD 相关度选出并排序经历条目.

    :param profile: 简历画像.
    :param job: 目标职位, 可为空 (此时只按时间新近度排序).
    :param max_items: 最多返回条目数.
    :param extra_jd_text: 额外 JD 文本 (如用户补充说明).
    """
    limit = max(0, int(max_items))
    if limit == 0:
        return []

    jd_text = _job_text(job)
    if extra_jd_text:
        jd_text = f"{jd_text}\n{extra_jd_text}"
    jd_skills = _jd_skills(profile, jd_text)
    jd_tokens = _tokens(jd_text)

    candidates = [
        item for item in profile.items if item.title.strip() or item.body.strip()
    ]
    scored = [
        (
            score_item(item, jd_skills, jd_tokens, profile.skills),
            _KIND_ORDER.get(item.kind, 9),
            item.id or 0,
            item,
        )
        for item in candidates
    ]
    scored.sort(key=lambda row: (-row[0], row[1], row[2]))
    return [row[3] for row in scored[:limit]]


def _rewrite_messages(
    item: ProfileItem,
    job: JobLike | None,
    allowed_skills: Sequence[str],
    jd_text: str,
) -> list[dict[str, str]]:
    """构造要求 LLM 仅改写措辞的消息."""
    skill_list = ", ".join(sorted({s for s in allowed_skills if s.strip()}))
    system = (
        "你是严谨的简历改写助手。只能改写措辞, 不得新增、删除或篡改任何事实、"
        "经历、公司、项目或数字。只能使用给定技能列表中的技能词, 严禁出现列表中"
        f"没有的技能。允许出现的技能词: {skill_list or '无'}。"
        "输出 2-4 条 Markdown 列表项, 每行以 '- ' 开头, 使用中文。"
    )
    title = job.title if job is not None else ""
    user = (
        f"目标职位: {title}\n"
        f"JD 关键词: {jd_text[:800]}\n\n"
        f"原始经历:\n{item.body}"
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def render_markdown(
    profile: Profile,
    items: Sequence[ProfileItem] | None = None,
    *,
    job: JobLike | None = None,
    bodies: Sequence[str] | None = None,
    title: str = "个人简历",
) -> str:
    """把选中的条目渲染成 Markdown 简历.

    :param bodies: 与 ``items`` 对齐的正文覆盖值; ``None`` 时使用原始正文.
    """
    selected = list(items) if items is not None else list(profile.items)
    allowed = {
        normalize_skill(skill.skill) for skill in profile.skills if skill.skill
    }
    jd_skills = _jd_skills(profile, _job_text(job)) if job is not None else set()

    lines: list[str] = [f"# {title}", ""]

    if profile.skills:
        ordered = sorted(
            profile.skills,
            key=lambda skill: (
                normalize_skill(skill.skill) not in jd_skills,
                skill.id or 0,
            ),
        )
        lines.append("## 技能")
        for skill in ordered:
            meta: list[str] = []
            if skill.level:
                meta.append(skill.level)
            if skill.years is not None:
                meta.append(f"{skill.years:g} 年")
            suffix = f" ({', '.join(meta)})" if meta else ""
            evidence = f": {skill.evidence}" if skill.evidence else ""
            lines.append(f"- {skill.skill}{suffix}{evidence}")
        lines.append("")

    grouped: dict[str, list[tuple[int, ProfileItem]]] = {}
    for idx, item in enumerate(selected):
        grouped.setdefault(item.kind, []).append((idx, item))

    for kind, heading in _KIND_HEADING:
        group = grouped.get(kind)
        if not group:
            continue
        lines.append(f"## {heading}")
        for idx, item in group:
            period = ""
            if item.start or item.end:
                period = f" ({item.start} - {item.end})"
            lines.append(f"### {item.title or heading}{period}")
            body = item.body
            if bodies is not None and idx < len(bodies):
                body = bodies[idx]
            if body and body.strip():
                lines.append(body.strip())
            tags = [
                skill
                for skill in item.skills
                if normalize_skill(skill) in allowed
            ]
            if tags:
                lines.append(f"技能: {', '.join(tags)}")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


@dataclass
class ResumeResult:
    """简历生成结果."""

    markdown: str
    items: list[ProfileItem]
    used_llm: bool = False
    fallback_reason: str = ""


def _dedupe(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def build_resume(
    profile: Profile,
    job: JobLike | None = None,
    *,
    llm_chat: ChatFn | None = None,
    use_llm: bool = False,
    max_items: int = 6,
    title: str = "个人简历",
) -> ResumeResult:
    """生成针对某个 JD 的 Markdown 简历.

    :param profile: 简历画像 (技能 + 经历).
    :param job: 目标职位.
    :param llm_chat: 可注入的 LLM 调用函数, 接收消息列表返回文本.
    :param use_llm: 是否启用 LLM 改写措辞.
    :param max_items: 最多选入的条目数.
    :param title: 简历标题.
    """
    allowed_names = [s.skill for s in profile.skills if s.skill.strip()]
    allowed_norm = {normalize_skill(name) for name in allowed_names}

    selected = select_items(profile, job, max_items=max_items)
    reasons: list[str] = []
    bodies: list[str] | None = None
    used_llm = False

    if use_llm and selected:
        chat_fn: ChatFn = llm_chat or default_chat
        rewritten_bodies: list[str] = []
        any_ok = False
        jd_text = _job_text(job)

        for item in selected:
            if not item.body.strip():
                rewritten_bodies.append(item.body)
                continue
            messages = _rewrite_messages(item, job, allowed_names, jd_text)
            try:
                output = chat_fn(messages)
            except Exception as exc:  # noqa: BLE001 - LLM 失败一律回退
                reasons.append(f"LLM 调用失败: {exc}")
                rewritten_bodies.append(item.body)
                continue

            output = (output or "").strip()
            problems = (
                validate_rewrite(item.body, output, allowed_norm)
                if output
                else ["LLM 返回空内容"]
            )
            if output and not problems:
                rewritten_bodies.append(output)
                any_ok = True
            else:
                reasons.extend(problems)
                rewritten_bodies.append(item.body)

        if any_ok:
            bodies = rewritten_bodies
            used_llm = True

    markdown = render_markdown(
        profile, selected, job=job, bodies=bodies, title=title
    )

    if bodies is not None:
        bad = validate_skills(markdown, allowed_norm)
        if bad:
            markdown = render_markdown(
                profile, selected, job=job, bodies=None, title=title
            )
            used_llm = False
            reasons.append("最终校验失败, 已回退未改写版本: " + ", ".join(bad))

    return ResumeResult(
        markdown=markdown,
        items=selected,
        used_llm=used_llm,
        fallback_reason="; ".join(_dedupe(reasons)),
    )


def build_docx(markdown: str, path: str | Path) -> bool:
    """把 Markdown 简历导出为 DOCX.

    需要可选依赖 ``python-docx``; 未安装时返回 ``False``.
    """
    try:
        from docx import Document
    except ImportError:
        return False

    document = Document()
    for raw_line in markdown.splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            continue
        if line.startswith("### "):
            document.add_heading(line[4:].strip(), level=3)
        elif line.startswith("## "):
            document.add_heading(line[3:].strip(), level=2)
        elif line.startswith("# "):
            document.add_heading(line[2:].strip(), level=1)
        elif line.lstrip().startswith("- "):
            document.add_paragraph(line.lstrip()[2:].strip(), style="List Bullet")
        else:
            document.add_paragraph(line.strip())

    target = Path(path)
    if str(target.parent) not in ("", "."):
        target.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(target))
    return True
