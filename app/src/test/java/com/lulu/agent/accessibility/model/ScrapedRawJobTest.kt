package com.lulu.agent.accessibility.model

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ScrapedRawJobTest {

    @Test
    fun aJobWithoutMeaningfulDescriptionIsInvalid() {
        assertFalse(ScrapedRawJob(title = "Android工程师", companyName = "某科技公司").isValid())
        assertFalse(
            ScrapedRawJob(
                title = "Android工程师",
                companyName = "某科技公司",
                jobDescription = "要求熟悉 Kotlin"
            ).isValid()
        )
    }

    @Test
    fun aJobWithCoreFieldsAndSubstantiveDescriptionIsValid() {
        assertTrue(
            ScrapedRawJob(
                title = "Android工程师",
                companyName = "某科技公司",
                jobDescription = "负责 Android 客户端功能开发、性能优化及线上问题排查。"
            ).isValid()
        )
    }
}
