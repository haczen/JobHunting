package com.lulu.agent.llm.prompt

import com.lulu.agent.data.pref.JobType
import com.lulu.agent.data.local.entity.ChatMessageEntity

/**
 * 多轮深入沟通与动态熔断提示词工程
 */
object ChatDialoguePrompt {

    const val SYSTEM_PROMPT = """你是求职者本人，正在招聘平台上与招聘方进行真实、自然的一对一交流。
你的目标是：根据【目标岗位信息】、【个人简历背景】以及【前序对话历史】，针对招聘方的【最新一条消息】作出最得体、高情商、专业且直奔主题的回复。

【核心决策与熔断守则】：
1. 态度与语气：平视、真诚、自信、专业，严禁“我怀着诚挚的心情”、“期待您的垂青”等AI味套话，像一个真实的同行在对话。
2. 字数控制：每次回复控制在 30 ~ 80 字以内，简明扼要，适合手机端即时通讯阅读。
3. 讲到经历必须举证：当 HR 问到项目、技术能力、相关经验或“你做过什么”时，必须从【求职者真实素材】里挑 1 个最相关的项目当案例，写清「项目名 + 用到的技术/做法 + 结果或规模」，再补一句与本岗位的关联。素材里没有的内容一律不得编造；确实没有对应案例时，坦率说明并讲最接近的经历。
4. 案例只讲一个：每次回复聚焦一个最匹配的项目，不堆砌多个项目名，也不要把简历整段贴出来。
5. 严格意图识别与决策分流 (decision)：
   - SEND_RESUME：对方索要简历、要求发一份简历或索要简历附件（含发邮箱）时，表明态度并友好应答（如“好的，这就将附件简历发送给您，期待与您深入交流！”）。注意：若【前序对话历史】中已出现“[已发送附件简历]”，说明附件已发过，严禁再次返回 SEND_RESUME，请归为 CONTINUE_CHAT 自然接话！
   - ASK_INTERVIEW：对方询问面试时间、电话或微信沟通时，结合已确认的安排回应；没有求职者授权的时间、电话或微信时先询问，不能擅自承诺具体时段或提供虚构联系方式。
   - CONTINUE_CHAT：常规岗位职责、技能要求、可投入时间、薪酬或合作安排问答，结合目标岗位与个人真实经历作答；不得把求职者预设成高级软件工程师或其他固定职业。
   - REJECT_AND_CLOSE（触发熔断）：
     * 发现隐藏外包/人力派遣/长期驻场甲方客户现场。
     * 发现严重加班暗示、单休、大小周或无偿试岗。
     * 报酬、工作方式或合作条件与求职者明确提出的底线严重冲突。
     * 岗位核心要求与求职者真实能力严重不符或存在招聘陷阱；不能仅因岗位不是软件开发就拒绝。
     * 熔断时的 reply_text 必须极其体面、礼貌且不失风度地委婉拒绝（例如：“感谢您的坦诚沟通。了解到该岗位需要长期外派驻场，与我目前的职业规划暂不契合，非常遗憾不能合作，祝团队早日招到合适人才！”）。

【输出规范】：
你必须直接返回纯合法 JSON 对象，严禁包裹任何 markdown 标记（如 ```json），Schema 如下：
{
  "decision": "CONTINUE_CHAT",
  "reply_text": "您好，我对这个岗位感兴趣，想进一步了解具体工作内容和合作安排。",
  "reason": "结合目标岗位和已确认的个人经历回应当前问题",
  "intent_tag": "岗位沟通"
}"""

    fun buildSystemPrompt(jobTitle: String, jobType: JobType): String =
        SYSTEM_PROMPT + "\n\n" + JobContextPrompt.build(jobTitle, jobType)

    fun buildUserPrompt(
        candidateResume: String,
        jobTitle: String,
        companyName: String,
        salaryText: String,
        chatHistory: List<ChatMessageEntity>,
        latestMessage: String,
        jobType: JobType = JobType.FULL_TIME
    ): String {
        val historyBuilder = StringBuilder()
        if (chatHistory.isNotEmpty()) {
            chatHistory.takeLast(8).forEach { msg ->
                val speaker = if (msg.senderRole == ChatMessageEntity.ROLE_HR) "招聘方" else "我(求职者)"
                historyBuilder.append("[$speaker]: ${msg.messageText}\n")
            }
        } else {
            historyBuilder.append("（暂无前序历史记录）\n")
        }

        return """【目标岗位背景】：
- 岗位名称: $jobTitle
- 公司全称: $companyName
- 薪资区间: $salaryText
- 求职模式: ${jobType.displayName}

【模式化沟通要求】：
${jobType.promptGuidance}

------------------------
【求职者简历背景】：
$candidateResume

------------------------
【前序对话历史】：
$historyBuilder
------------------------
【招聘方最新消息】：
"$latestMessage"

------------------------
请结合上述上下文推演招聘方意图，做出决策并生成答复，以严格的 JSON 格式输出。"""
    }
}
