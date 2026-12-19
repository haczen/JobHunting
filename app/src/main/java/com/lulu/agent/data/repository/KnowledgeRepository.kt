package com.lulu.agent.data.repository

import com.lulu.agent.agent.knowledge.KnowledgeRetriever
import com.lulu.agent.data.local.dao.KnowledgeDao
import com.lulu.agent.data.local.entity.KnowledgeEntity

/**
 * 知识库读写与检索入口。
 *
 * 所有方法都是 suspend，调用方需在协程中执行；数据库访问不涉及网络。
 */
class KnowledgeRepository(private val dao: KnowledgeDao) {

    suspend fun listAll(): List<KnowledgeEntity> = dao.listAll()

    suspend fun listEnabled(): List<KnowledgeEntity> = dao.listEnabled()

    fun observeAll() = dao.observeAll()

    suspend fun findById(id: Long): KnowledgeEntity? = dao.findById(id)

    suspend fun findByTitle(title: String): KnowledgeEntity? = dao.findByTitle(title)

    suspend fun count(): Int = dao.count()

    suspend fun save(entity: KnowledgeEntity): Long {
        val now = System.currentTimeMillis()
        return if (entity.id == 0L) {
            dao.insert(entity.copy(createdAt = now, updatedAt = now))
        } else {
            dao.update(entity.copy(updatedAt = now))
            entity.id
        }
    }

    suspend fun delete(entity: KnowledgeEntity) = dao.delete(entity)

    suspend fun deleteById(id: Long) = dao.deleteById(id)

    /**
     * 按岗位信息检索最相关的知识条目。
     *
     * 只在本地做字面匹配，不产生模型调用费用。
     */
    suspend fun retrieveFor(
        jobTitle: String,
        companyName: String = "",
        jobDescription: String = "",
        limit: Int = 4
    ): List<KnowledgeEntity> {
        val documents = dao.listEnabled()
        if (documents.isEmpty()) return emptyList()
        val query = listOf(jobTitle, companyName, jobDescription)
            .filter { it.isNotBlank() }
            .joinToString("\n")
        return KnowledgeRetriever.retrieve(documents, query, limit = limit)
    }

    /** 检索并渲染成提示词片段 */
    suspend fun renderFor(
        jobTitle: String,
        companyName: String = "",
        jobDescription: String = "",
        limit: Int = 4
    ): String = KnowledgeRetriever.render(
        retrieveFor(jobTitle, companyName, jobDescription, limit)
    )
}
