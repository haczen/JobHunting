package com.lulu.agent.llm

import com.lulu.agent.data.pref.JobType
import com.lulu.agent.llm.prompt.IcebreakGreetingPrompt
import com.lulu.agent.llm.prompt.JDEvaluatePrompt
import org.junit.Assert.assertEquals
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
}
