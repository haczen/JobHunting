package com.lulu.agent.accessibility.util

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class JobDetailTextParserTest {

    @Test
    fun parsesTitleCompanySalaryLocationAndMultiLineDescription() {
        val parsed = JobDetailTextParser.parse(
            listOf(
                "职位详情",
                "Android开发工程师",
                "25-35K·14薪",
                "杭州·余杭区·未来科技城",
                "3-5年",
                "本科",
                "杭州某科技有限公司",
                "职位描述：负责 Android 客户端核心业务开发与架构演进，持续提升应用稳定性。",
                "任职要求：熟悉 Kotlin，具备大型应用开发经验，拥有良好的沟通协作能力。",
                "立即沟通"
            )
        )

        assertEquals("Android开发工程师", parsed.title)
        assertEquals("杭州某科技有限公司", parsed.company)
        assertTrue(parsed.salary.contains("25-35K"))
        assertEquals("杭州·余杭区·未来科技城", parsed.location)
        assertTrue(parsed.description.contains("负责 Android 客户端核心业务开发"))
        assertTrue(parsed.description.contains("熟悉 Kotlin"))
        assertTrue(parsed.description.length >= 30)
        assertTrue(!parsed.description.contains("立即沟通"))
    }

    @Test
    fun filtersMetadataAndStopsBeforeCompanyIntroduction() {
        val parsed = JobDetailTextParser.parse(
            listOf(
                "Java开发工程师",
                "杭州",
                "5-10年",
                "本科",
                "30-50K·15薪",
                "某软件有限公司",
                "岗位职责",
                "负责服务端核心模块设计、开发和维护，持续优化服务性能与系统稳定性。",
                "公司介绍",
                "我们是一家专注行业解决方案并快速发展的公司。"
            )
        )

        assertEquals("Java开发工程师", parsed.title)
        assertEquals("某软件有限公司", parsed.company)
        assertTrue(parsed.description.contains("负责服务端核心模块"))
        assertTrue(!parsed.description.contains("公司介绍"))
        assertTrue(!parsed.description.contains("专注行业解决方案"))
    }

    @Test
    fun returnsEmptyDescriptionWhenPageHasNoJobDescription() {
        val parsed = JobDetailTextParser.parse(listOf("职位详情", "产品经理", "某互联网公司", "立即沟通"))
        assertEquals("", parsed.description)
    }
}
