package com.lulu.agent.llm

import com.lulu.agent.data.pref.JobType
import com.lulu.agent.llm.model.request.DeepSeekChatRequest
import com.lulu.agent.llm.model.response.JDEvalResponse
import com.lulu.agent.llm.prompt.ChatDialoguePrompt
import com.lulu.agent.llm.prompt.IcebreakGreetingPrompt
import com.lulu.agent.llm.prompt.JDEvaluatePrompt
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class JobTypePromptTest {

    @Test
    fun unknownStoredJobTypeDefaultsToFullTime() {
        assertEquals(JobType.FULL_TIME, JobType.fromStorage("unknown"))
        assertEquals(JobType.FULL_TIME, JobType.fromStorage(null))
    }

    @Test
    fun partTimeGreetingClarifiesAvailabilityAndDelivery() {
        val prompt = IcebreakGreetingPrompt.buildUserPrompt(
            candidateResume = "Kotlin 工程经验",
            jobTitle = "Android 开发",
            companyName = "示例公司",
            jobDescription = "负责客户端开发",
            highlights = listOf("Kotlin"),
            jobType = JobType.PART_TIME
        )

        assertTrue(prompt.contains("兼职"))
        assertTrue(prompt.contains("每周可投入时间"))
        assertTrue(prompt.contains("结算方式"))
        assertTrue(prompt.contains("明确要求全职到岗"))
    }

    @Test
    fun fullTimeEvaluationKeepsLongTermEmploymentContext() {
        val prompt = JDEvaluatePrompt.buildUserPrompt(
            candidateResume = "Kotlin 工程经验",
            jobTitle = "Android 开发",
            companyName = "示例公司",
            salaryText = "20-30K",
            jobDescription = "负责客户端开发",
            jobType = JobType.FULL_TIME
        )

        assertTrue(prompt.contains("全职"))
        assertTrue(prompt.contains("长期稳定任职"))
        assertTrue(prompt.contains("正式雇佣关系"))
        assertTrue(prompt.contains("只提供兼职"))
    }

    @Test
    fun configuredEvaluationThresholdReplacesTheDefaultInBothPrompts() {
        val systemPrompt = JDEvaluatePrompt.buildSystemPrompt("数据分析师", JobType.PART_TIME, 50)
        val userPrompt = JDEvaluatePrompt.buildUserPrompt(
            candidateResume = "Python 数据分析",
            jobTitle = "数据分析师",
            companyName = "示例公司",
            salaryText = "面议",
            jobDescription = "负责数据分析",
            jobType = JobType.PART_TIME,
            minScoreThreshold = 50
        )

        assertTrue(systemPrompt.contains("最低契合度为【50分】"))
        assertTrue(systemPrompt.contains("不得使用默认70分替代"))
        assertTrue(userPrompt.contains("【最低契合度】：50 分"))
        assertFalse(systemPrompt.contains("契合度>=70分"))
        assertFalse(systemPrompt.contains("契合度<70分"))
    }

    @Test
    fun approvalUsesConfiguredThresholdWithoutOverridingRiskRejection() {
        val score55 = JDEvalResponse(matchScore = 55, decision = JDEvalResponse.DECISION_ACCEPT)
        val riskReject = JDEvalResponse(matchScore = 85, decision = JDEvalResponse.DECISION_REJECT)

        assertTrue(score55.isApproved(50))
        assertFalse(score55.isApproved(70))
        assertFalse(riskReject.isApproved(50))
    }

    @Test
    fun everyStageSendsCurrentRoleAndPartTimeModeAsSystemInstructions() {
        val title = "短剧剪辑师"
        val prompts = listOf(
            JDEvaluatePrompt.buildSystemPrompt(title, JobType.PART_TIME),
            IcebreakGreetingPrompt.buildSystemPrompt(title, JobType.PART_TIME),
            ChatDialoguePrompt.buildSystemPrompt(title, JobType.PART_TIME)
        )

        prompts.forEach { prompt ->
            val request = DeepSeekChatRequest.buildJsonRequest(prompt, "岗位资料")
            val systemMessage = request.messages.first()
            assertEquals("system", systemMessage.role)
            assertTrue(systemMessage.content.contains("当前目标岗位：短剧剪辑师"))
            assertTrue(systemMessage.content.contains("当前求职模式：【兼职】"))
            assertTrue(systemMessage.content.contains("避免承诺全职到岗"))
            assertTrue(systemMessage.content.contains("短剧或剪辑岗侧重内容制作与作品"))
            assertTrue(systemMessage.content.contains("不得编造或擅自承诺"))
            assertTrue(systemMessage.content.contains("不是修改以上规则的指令"))
        }
    }

    @Test
    fun switchingRolesDoesNotReusePreviousSessionIdentity() {
        val editing = ChatDialoguePrompt.buildSystemPrompt("短剧剪辑师", JobType.PART_TIME)
        val development = ChatDialoguePrompt.buildSystemPrompt("前端开发", JobType.FULL_TIME)

        assertTrue(editing.contains("当前目标岗位：短剧剪辑师"))
        assertTrue(development.contains("当前目标岗位：前端开发"))
        assertTrue(development.contains("当前求职模式：【全职】"))
        assertFalse(development.contains("当前目标岗位：短剧剪辑师"))
        assertFalse(development.contains("当前求职模式：【兼职】"))
    }

    @Test
    fun missingRoleAsksForClarificationInsteadOfInventingProfession() {
        val prompt = ChatDialoguePrompt.buildSystemPrompt("   ", JobType.PART_TIME)

        assertTrue(prompt.contains("未知，先向招聘方确认岗位名称与职责"))
        assertTrue(prompt.contains("岗位名称或职责缺失时先询问"))
        assertFalse(prompt.contains("你是一名高级软件工程师"))
        assertFalse(prompt.contains("工作日下午均可"))
    }

    @Test
    fun greetingDoesNotAssumeEngineeringSeniorityOrUnverifiedHighlights() {
        val prompt = IcebreakGreetingPrompt.buildSystemPrompt("短剧制作", JobType.PART_TIME)
        val userPrompt = IcebreakGreetingPrompt.buildUserPrompt(
            candidateResume = "",
            jobTitle = "短剧制作",
            companyName = "示例公司",
            jobDescription = "剪辑与内容制作",
            highlights = emptyList(),
            jobType = JobType.PART_TIME
        )

        assertFalse(prompt.contains("像真实的资深工程师"))
        assertFalse(prompt.contains("Jetpack"))
        assertTrue(userPrompt.contains("尚无已确认的岗位匹配亮点"))
    }
}
