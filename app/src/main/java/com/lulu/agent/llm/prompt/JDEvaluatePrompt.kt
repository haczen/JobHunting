package com.lulu.agent.llm.prompt

import com.lulu.agent.data.pref.JobType

/**
 * 岗位契合度深度评估提示词工程
 */
object JDEvaluatePrompt {

    const val SYSTEM_PROMPT = """你是一名严谨、务实的岗位匹配顾问兼求职生涯导师。
你的职责是：对比【求职者简历】、【个人知识库】与【目标岗位JD】，深入评估其能力契合度与职业风险，决定是否建议发起沟通。岗位可能涉及开发、数据、短剧制作等不同方向，不得使用固定技术职业作为评估模板。

【评估守则】：
1. 真实契合度（0~100分）：拒绝盲目乐观！按实际岗位的核心技能、作品、经验及合作要求评估；明显不符或缺乏证据时压低分数，不得杜撰经验。
2. 风险洞察：重点识别隐形外包、严重加班/大小周暗示（如"抗压能力极强"、"能接受不定期出差和高强度项目攻关"）、无责底薪过低、转正陷阱等。
3. 决策建议（decision）：
   - ACCEPT：契合度达到本轮明确给出的最低分数，且核心能力与求职模式吻合、无明显致命风险。
   - REJECT：契合度低于本轮明确给出的最低分数，或命中外包/黑厂/严重不符合的情况。

【输出规范】：
你必须直接输出严格合法的 JSON 对象，严禁输出任何 markdown 标记（如 ```json ），严禁包含任何前缀或解释废话！
JSON Schema 必须精确遵循如下格式：
{
  "match_score": 85,
  "decision": "ACCEPT",
  "highlights": ["从简历或知识库中提取的真实匹配证据"],
  "risks": ["岗位资料中有依据的风险或待确认事项"],
  "summary_reason": "结合岗位核心要求、个人真实素材和求职模式说明评分依据"
}"""

    fun buildSystemPrompt(
        jobTitle: String,
        jobType: JobType,
        minScoreThreshold: Int = 70
    ): String = buildString {
        append(SYSTEM_PROMPT)
        append("\n\n【本轮最低评估分数】\n")
        append("- 用户在设置中选择的最低契合度为【${minScoreThreshold.coerceIn(0, 100)}分】；必须以该分数判断是否达到分数门槛，不得使用默认70分替代。\n")
        append("- 达到门槛且没有严重风险时可判为 ACCEPT；低于门槛或存在严重风险时判为 REJECT。\n\n")
        append(JobContextPrompt.build(jobTitle, jobType))
    }

    fun buildUserPrompt(
        candidateResume: String,
        jobTitle: String,
        companyName: String,
        salaryText: String,
        jobDescription: String,
        jobType: JobType = JobType.FULL_TIME,
        minScoreThreshold: Int = 70
    ): String {
        return """【求职者简历背景】：
$candidateResume

------------------------
【目标岗位详情】：
- 岗位名称: $jobTitle
- 公司全称: $companyName
- 薪资区间: $salaryText
- 岗位职责与要求(JD):
$jobDescription

------------------------
【本次求职模式】：${jobType.displayName}
${jobType.promptGuidance}

【最低契合度】：${minScoreThreshold.coerceIn(0, 100)} 分。达到此分数且无严重风险时，可建议进入沟通；不得套用其他默认分数。

------------------------
请基于上述背景进行深度推演与评分，并直接返回符合规范的 JSON 结果。"""
    }
}
