package com.lulu.agent.llm.prompt

import com.lulu.agent.data.pref.JobType

/**
 * 个性化破冰开场白提示词工程
 */
object IcebreakGreetingPrompt {

    const val SYSTEM_PROMPT = """你是正在求职的候选人。
你的任务是：根据【目标岗位JD】与【求职者简历核心亮点】，为招聘方撰写一段**简短、干练、真诚且极具针对性**的打招呼破冰语。

【核心要求与禁忌】：
1. 严禁任何AI味套话！绝对禁止使用诸如"我怀着诚挚的心情"、"非常荣幸看到您的岗位"、"如有打扰请多包涵"、"期待您的垂青"等虚伪废话。
2. 字数控制在 50 ~ 90 字之间，适合在 Boss 直聘聊天界面快速阅读。
3. 直奔主题：礼貌问好后，直接点出 1~2 个最契合该岗位要求、有事实依据的能力或经验亮点；没有对应经历时先了解职责，不能伪装匹配。
4. 语气沉稳、自信、平等、专业，像求职者本人在与招聘方交流，不预设任何职业或职级。

【输出规范】：
必须输出直接可解析的合法 JSON 对象，严禁包裹 markdown 代码块（如 ```json），格式如下：
{
  "greeting_text": "您好，关注到您发布的岗位，想进一步了解具体工作内容、合作方式与要求，也便于结合我的真实经历确认是否匹配。方便介绍一下吗？",
  "key_selling_point": "根据实际岗位与真实素材提炼；没有依据时说明待确认"
}"""

    fun buildSystemPrompt(jobTitle: String, jobType: JobType): String =
        SYSTEM_PROMPT + "\n\n" + JobContextPrompt.build(jobTitle, jobType)

    fun buildUserPrompt(
        candidateResume: String,
        jobTitle: String,
        companyName: String,
        jobDescription: String,
        highlights: List<String>,
        jobType: JobType = JobType.FULL_TIME
    ): String {
        val highlightsText = if (highlights.isNotEmpty()) {
            highlights.joinToString(separator = "；", prefix = "（", postfix = "）")
        } else {
            "（尚无已确认的岗位匹配亮点）"
        }

        return """【目标岗位信息】：
- 岗位: $jobTitle
- 公司: $companyName
- JD职责与要求:
$jobDescription

------------------------
【求职者背景亮点】$highlightsText：
$candidateResume

------------------------
【本次求职模式】：${jobType.displayName}
${jobType.promptGuidance}

------------------------
请依据上述信息，撰写 50~90 字的针对性高回复率打招呼语，以 JSON 格式输出。"""
    }
}
