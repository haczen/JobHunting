package com.lulu.agent.agent.knowledge

import com.lulu.agent.data.local.entity.KnowledgeEntity

/**
 * 本地知识检索：0 Token 的关键词/字面加权打分。
 *
 * 设计目标：在没有向量库、不额外消耗模型额度的前提下，
 * 从知识库里挑出与目标 JD 最相关的若干条素材。
 * 支持中英混排：英文按词切分，中文按二元组切分。
 */
object KnowledgeRetriever {

    private val latinToken = Regex("[a-zA-Z0-9_+#.\\-]{2,}")
    private val cjk = Regex("[\\u4e00-\\u9fa5]")

    /** 统计类停用词，避免"负责/熟悉/要求"这类词拉高无关条目 */
    private val stopWords = setOf(
        "负责", "熟悉", "了解", "掌握", "具备", "要求", "优先", "相关", "工作", "能力",
        "经验", "以上", "以及", "我们", "公司", "岗位", "职位", "进行", "能够", "完成"
    )

    /** 把文本切成检索词元 */
    fun tokenize(text: String): Set<String> {
        if (text.isBlank()) return emptySet()
        val tokens = mutableSetOf<String>()
        latinToken.findAll(text.lowercase()).forEach { tokens.add(it.value) }
        val chars = text.filter { cjk.matches(it.toString()) }
        for (i in 0 until chars.length - 1) {
            val bigram = chars.substring(i, i + 2)
            if (bigram !in stopWords) tokens.add(bigram)
        }
        return tokens
    }

    /**
     * 选出与 [query] 最相关的知识条目。
     *
     * @param limit 最多返回几条
     * @param minScore 低于该分数的丢弃
     */
    fun retrieve(
        documents: List<KnowledgeEntity>,
        query: String,
        limit: Int = 4,
        minScore: Double = 1.0
    ): List<KnowledgeEntity> {
        if (documents.isEmpty() || query.isBlank()) return emptyList()
        val queryTokens = tokenize(query)
        if (queryTokens.isEmpty()) return emptyList()

        val ranked = documents
            .filter { it.enabled }
            .map { doc -> doc to score(doc, queryTokens) }
            .filter { (_, s) -> s >= minScore }
            .sortedByDescending { (_, s) -> s }
            .take(limit)
            .map { (doc, _) -> doc }

        if (ranked.isNotEmpty()) return ranked

        // 没有关键词命中时，回退到权重最高的素材，保证回复仍有真实案例可引用
        return documents
            .filter { it.enabled }
            .sortedWith(compareByDescending<KnowledgeEntity> { it.weight }
                .thenByDescending { it.updatedAt })
            .take(minOf(2, limit))
    }

    /** 单条打分：标题、标签、正文分别计权，再叠加手动权重 */
    private fun score(doc: KnowledgeEntity, queryTokens: Set<String>): Double {
        val titleTokens = tokenize(doc.title)
        val tagTokens = tokenize(doc.tags)
        val bodyTokens = tokenize(doc.content)

        var score = 0.0
        for (token in queryTokens) {
            if (token in titleTokens) score += 3.0
            if (token in tagTokens) score += 2.0
            if (token in bodyTokens) score += 1.0
        }
        // 手动权重只做轻微倾斜，避免覆盖相关性
        score += doc.weight * 0.5
        return score
    }

    /** 把选中的条目拼成可直接注入提示词的文本 */
    fun render(documents: List<KnowledgeEntity>): String {
        if (documents.isEmpty()) return "（未命中知识库条目）"
        return documents.joinToString("\n\n") { doc ->
            buildString {
                append("【").append(doc.title).append("】")
                if (doc.tags.isNotBlank()) append("（标签：").append(doc.tags).append("）")
                append("\n").append(doc.content.trim())
            }
        }
    }
}