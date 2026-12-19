package com.lulu.agent.agent.knowledge

import com.google.gson.JsonParser
import com.lulu.agent.data.local.entity.KnowledgeEntity
import com.lulu.agent.data.repository.ConfigRepository
import com.lulu.agent.data.repository.KnowledgeRepository

data class KnowledgeImportDocument(
    val resume: String = "",
    val replaceResume: Boolean = false,
    val knowledge: List<KnowledgeEntity> = emptyList()
)

data class KnowledgeImportResult(val imported: Int, val skipped: Int, val profileUpdated: Boolean)

object KnowledgeImport {
    fun parseJson(text: String): KnowledgeImportDocument {
        val root = JsonParser.parseString(text.removePrefix("\uFEFF")).asJsonObject
        require(root.has("knowledge") || root.has("resume")) { "JSON 需要包含 knowledge 或 resume" }
        val knowledge = root.getAsJsonArray("knowledge")?.map { element ->
            val item = element.asJsonObject
            val title = item.get("title")?.asString.orEmpty().trim()
            val content = item.get("content")?.asString.orEmpty().trim()
            require(title.isNotEmpty() && content.isNotEmpty()) { "素材标题和内容不能为空" }
            val category = item.get("category")?.asString ?: KnowledgeEntity.CATEGORY_PROJECT
            require(category in KnowledgeEntity.CATEGORIES) { "不支持的素材分类" }
            KnowledgeEntity(
                category = category,
                title = title,
                content = content,
                tags = item.get("tags")?.asString.orEmpty(),
                weight = item.get("weight")?.asInt ?: 0
            )
        }.orEmpty()
        return KnowledgeImportDocument(
            resume = root.get("resume")?.asString.orEmpty(),
            replaceResume = root.get("replaceResume")?.asBoolean == true,
            knowledge = knowledge
        )
    }

    suspend fun merge(
        document: KnowledgeImportDocument,
        knowledgeRepository: KnowledgeRepository,
        configRepository: ConfigRepository
    ): KnowledgeImportResult {
        var imported = 0
        var skipped = 0
        for (item in document.knowledge) {
            if (knowledgeRepository.findByTitle(item.title) != null) {
                skipped++
            } else {
                knowledgeRepository.save(item)
                imported++
            }
        }
        val profileUpdated = document.resume.isNotBlank() &&
            (document.replaceResume || configRepository.getResumeMarkdown().isBlank())
        if (profileUpdated) configRepository.setResumeMarkdown(document.resume)
        return KnowledgeImportResult(imported, skipped, profileUpdated)
    }
}
