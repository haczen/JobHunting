package com.lulu.agent.agent.knowledge

import com.lulu.agent.data.local.entity.KnowledgeEntity
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class KnowledgeImportTest {
    @Test
    fun parsesUnifiedProfileAndCategorizedKnowledge() {
        val document = KnowledgeImport.parseJson("""{
            "resume":"个人真实背景",
            "replaceResume":true,
            "knowledge":[{"category":"profile","title":"个人背景","content":"经历","tags":"背景","weight":2}]
        }""")

        assertEquals("个人真实背景", document.resume)
        assertTrue(document.replaceResume)
        assertEquals(KnowledgeEntity.CATEGORY_PROFILE, document.knowledge.single().category)
        assertEquals(2, document.knowledge.single().weight)
    }

    @Test
    fun defaultsToPreservingExistingProfileAndAcceptsUtf8Bom() {
        val document = KnowledgeImport.parseJson("\uFEFF" + """{
            "knowledge":[{"title":"短剧作品","content":"用户确认的作品"}]
        }""")

        assertFalse(document.replaceResume)
        assertEquals("", document.resume)
        assertEquals(KnowledgeEntity.CATEGORY_PROJECT, document.knowledge.single().category)
    }

    @Test(expected = IllegalArgumentException::class)
    fun rejectsUnrecognizedDocument() {
        KnowledgeImport.parseJson("""{"other":"not knowledge"}""")
    }

    @Test(expected = IllegalArgumentException::class)
    fun validatesAllEntriesBeforeWritingAnything() {
        KnowledgeImport.parseJson("""{
            "knowledge":[{"title":"有效条目","content":"内容"},{"title":"无效条目","content":""}]
        }""")
    }

    @Test(expected = IllegalArgumentException::class)
    fun rejectsUnknownCategory() {
        KnowledgeImport.parseJson("""{"knowledge":[{"category":"unknown","title":"标题","content":"内容"}]}""")
    }
}
