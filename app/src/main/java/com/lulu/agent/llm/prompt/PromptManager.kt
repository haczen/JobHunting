package com.lulu.agent.llm.prompt

import com.lulu.agent.accessibility.model.ScrapedRawJob
import com.lulu.agent.accessibility.model.UnreadChatSession
import com.lulu.agent.data.pref.JobType
import com.lulu.agent.data.local.entity.ChatMessageEntity
import com.lulu.agent.data.local.entity.JobEntity
import com.lulu.agent.data.repository.ConfigRepository
import com.lulu.agent.data.repository.KnowledgeRepository
import com.lulu.agent.llm.model.request.DeepSeekChatRequest

/**
 * 提示词装配工厂。
 *
 * 在原有"评估 / 破冰 / 代聊 / 深度分析"基础上，增加：
 * - 知识库检索结果注入（岗位定制回复）
 * - 针对性简历定制（现场生成）
 */
class PromptManager(
    private val configRepository: ConfigRepository,
    private val knowledgeRepository: KnowledgeRepository? = null
) {

    /** 检索与岗位相关的知识素材，检索失败时返回空串 */
    private suspend fun knowledgeBlock(
        jobTitle: String,
        companyName: String,
        jobDescription: String,
        limit: Int = 4,
        extraQuery: String = ""
    ): String {
        val repository = knowledgeRepository ?: return ""
        return try {
            val query = if (extraQuery.isBlank()) jobDescription else jobDescription + "\n" + extraQuery
            val rendered = repository.renderFor(jobTitle, companyName, query, limit)
            if (rendered.contains("未命中知识库条目")) "" else rendered
        } catch (e: Exception) {
            ""
        }
    }

    /** 装配岗位契合度评估请求 */
    suspend fun buildEvaluationRequest(
        rawJob: ScrapedRawJob,
        model: String = DeepSeekChatRequest.MODEL_CHAT,
        jobType: JobType = configRepository.getJobType(),
        minScoreThreshold: Int = configRepository.getMatchThreshold()
    ): DeepSeekChatRequest {
        val resume = configRepository.getResumeMarkdown().ifBlank {
            "求职者尚未配置个人背景；仅依据知识库中的真实素材评估，资料不足时明确标记待确认，不得假设职业、职级或经历。"
        }

        val userPrompt = JDEvaluatePrompt.buildUserPrompt(
            candidateResume = resume,
            jobTitle = rawJob.title,
            companyName = rawJob.companyName,
            salaryText = rawJob.salaryText,
            jobDescription = rawJob.jobDescription,
            jobType = jobType,
            minScoreThreshold = minScoreThreshold
        )

        val knowledge = knowledgeBlock(
            rawJob.title, rawJob.companyName, rawJob.jobDescription, limit = 4
        )
        val finalPrompt = if (knowledge.isBlank()) {
            userPrompt
        } else {
            userPrompt + "\n\n【可引用的真实素材（评估时作为能力证据，不得编造）】\n" + knowledge
        }

        return DeepSeekChatRequest.buildJsonRequest(
            systemPrompt = JDEvaluatePrompt.buildSystemPrompt(rawJob.title, jobType, minScoreThreshold),
            userPrompt = finalPrompt,
            model = model,
            temperature = 0.2
        )
    }

    /** 装配破冰打招呼请求（注入知识库素材，使开场更具体） */
    suspend fun buildGreetingRequest(
        rawJob: ScrapedRawJob,
        highlights: List<String> = emptyList(),
        model: String = DeepSeekChatRequest.MODEL_CHAT,
        jobType: JobType = configRepository.getJobType()
    ): DeepSeekChatRequest {
        val resume = configRepository.getResumeMarkdown()

        val basePrompt = IcebreakGreetingPrompt.buildUserPrompt(
            candidateResume = resume,
            jobTitle = rawJob.title,
            companyName = rawJob.companyName,
            jobDescription = rawJob.jobDescription,
            highlights = highlights,
            jobType = jobType
        )
        val knowledge = knowledgeBlock(
            rawJob.title, rawJob.companyName, rawJob.jobDescription
        )
        val userPrompt = if (knowledge.isBlank()) {
            basePrompt
        } else {
            basePrompt + "\n\n【可引用的真实素材（仅供取材，不得编造）】\n" + knowledge
        }

        return DeepSeekChatRequest.buildJsonRequest(
            systemPrompt = IcebreakGreetingPrompt.buildSystemPrompt(rawJob.title, jobType),
            userPrompt = userPrompt,
            model = model,
            temperature = 0.5
        )
    }

    /** 装配多轮代聊请求：JD + 历史 + 知识库 */
    suspend fun buildDialogueRequest(
        session: UnreadChatSession,
        chatHistory: List<ChatMessageEntity>,
        jobDescription: String = "",
        model: String = DeepSeekChatRequest.MODEL_CHAT,
        jobType: JobType = configRepository.getJobType()
    ): DeepSeekChatRequest {
        val resume = configRepository.getResumeMarkdown().ifBlank {
            "求职者尚未配置个人背景；仅依据知识库中的真实素材作答，资料不足时先确认，不得虚构职业、职级或经历。"
        }

        val basePrompt = ChatDialoguePrompt.buildUserPrompt(
            candidateResume = resume,
            jobTitle = session.jobTitle,
            companyName = session.companyName,
            salaryText = session.salaryText,
            chatHistory = chatHistory,
            latestMessage = session.lastMessage,
            jobType = jobType
        )
        // 检索时同时参考岗位 JD、HR 当前问题与最近几轮对话，确保能命中具体项目案例
        val retrievalQuery = buildString {
            append(session.lastMessage)
            chatHistory.takeLast(4).forEach { message ->
                append('\n').append(message.messageText)
            }
        }
        val knowledge = knowledgeBlock(
            session.jobTitle, session.companyName, jobDescription, limit = 5,
            extraQuery = retrievalQuery
        )
        val userPrompt = buildString {
            append(basePrompt)
            if (jobDescription.isNotBlank()) {
                append("\n\n【该岗位 JD（用于对齐提问）】\n").append(jobDescription.trim())
            }
            if (knowledge.isNotBlank()) {
                append("\n\n【求职者真实素材（回答时优先引用，禁止编造）】\n").append(knowledge)
            }
        }

        return DeepSeekChatRequest.buildJsonRequest(
            systemPrompt = ChatDialoguePrompt.buildSystemPrompt(session.jobTitle, jobType),
            userPrompt = userPrompt,
            model = model,
            temperature = 0.4
        )
    }

    /** 装配深度分析提示词 */
    suspend fun buildDeepAnalysisPrompts(job: JobEntity): Pair<String, String> {
        val resume = configRepository.getResumeMarkdown().ifBlank {
            "求职者尚未填写个人背景，请按目标岗位与知识库中的真实素材给出建议；资料不足时说明限制，不得假设职业或职级。"
        }

        val systemPrompt = ResumeAnalysisPrompt.SYSTEM_PROMPT

        val jd = job.jobDescription.ifBlank { "（未抓取到岗位 JD 原文，请结合岗位名称、薪资、公司规模合理推断）" }
        val existingEval = buildString {
            if (job.matchScore >= 0) append("初筛评分: ${job.matchScore}分")
            if (job.evalReason.isNotBlank()) {
                if (isNotEmpty()) append(" | ")
                append("初筛理由: ${job.evalReason}")
            }
        }.ifBlank { "无" }

        val hrInfo = listOf(job.hrName, job.hrTitle, job.hrActiveStatus)
            .filter { it.isNotBlank() }
            .joinToString(" · ")
            .ifBlank { "未知" }

        val userPrompt = """【求职者简历】
$resume

------------------------
【目标岗位信息】
- 岗位名称: ${job.title}
- 公司名称: ${job.companyName.ifBlank { "未知" }}
- 薪资范围: ${job.salaryText.ifBlank { "未知" }}
- 工作城市: ${job.city.ifBlank { "未知" }}
- HR 信息: $hrInfo
- 初筛记录: $existingEval
- 岗位职责与要求(JD):
$jd"""

        val knowledge = knowledgeBlock(
            job.title, job.companyName, job.jobDescription, limit = 6
        )
        val finalPrompt = if (knowledge.isBlank()) {
            userPrompt
        } else {
            userPrompt + "\n\n------------------------\n【可引用的真实素材（分析时作为能力证据，不得编造）】\n" + knowledge
        }

        return systemPrompt to finalPrompt
    }

    /**
     * 装配"针对性简历定制"提示词。
     *
     * 输入：基础简历 + 目标岗位 + 命中的知识库素材；
     * 输出：针对该岗位重排、强化的简历 Markdown。
     */
    suspend fun buildTailoredResumePrompts(
        jobTitle: String,
        companyName: String,
        salaryText: String,
        jobDescription: String,
        extraInstruction: String = ""
    ): Pair<String, String> {
        val resume = configRepository.getResumeMarkdown().ifBlank {
            "求职者尚未配置基础简历，请仅依据知识库素材组织一份可投递的简历。"
        }
        val knowledge = knowledgeBlock(jobTitle, companyName, jobDescription, limit = 6)

        val userPrompt = buildString {
            append("【基础简历】\n").append(resume.trim())
            append("\n\n------------------------\n【目标岗位】\n")
            append("- 岗位名称: ").append(jobTitle).append('\n')
            append("- 公司名称: ").append(companyName.ifBlank { "未知" }).append('\n')
            append("- 薪资范围: ").append(salaryText.ifBlank { "未知" }).append('\n')
            if (jobDescription.isNotBlank()) {
                append("- 岗位职责与要求(JD):\n").append(jobDescription.trim()).append('\n')
            }
            if (knowledge.isNotBlank()) {
                append("\n------------------------\n【可引用的真实素材】\n").append(knowledge)
            }
            if (extraInstruction.isNotBlank()) {
                append("\n\n------------------------\n【本次定制要求】\n").append(extraInstruction.trim())
            }
            append("\n\n------------------------\n")
            append("请输出针对该岗位定制的简历 Markdown 正文，不要输出解释性文字。")
        }

        return ResumeTailorPrompt.SYSTEM_PROMPT to userPrompt
    }
}
