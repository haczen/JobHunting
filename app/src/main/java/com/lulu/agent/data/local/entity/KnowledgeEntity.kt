package com.lulu.agent.data.local.entity

import androidx.room.ColumnInfo
import androidx.room.Entity
import androidx.room.Index
import androidx.room.PrimaryKey

/**
 * 知识库条目：项目经历、技能细节、量化成果、常见问答等。
 *
 * 与简历（一段整体 Markdown）互补：简历是"面"，知识库是"点"，
 * 用于按岗位检索出最相关的素材，喂给回复与简历定制。
 */
@Entity(
    tableName = "knowledge",
    indices = [
        Index(value = ["category"]),
        Index(value = ["enabled"]),
        Index(value = ["updated_at"])
    ]
)
data class KnowledgeEntity(
    @PrimaryKey(autoGenerate = true)
    val id: Long = 0,

    /** 分类：project / skill / achievement / qa / preference */
    @ColumnInfo(name = "category")
    val category: String = CATEGORY_PROJECT,

    @ColumnInfo(name = "title")
    val title: String,

    @ColumnInfo(name = "content")
    val content: String,

    /** 逗号分隔的标签，用于检索加权 */
    @ColumnInfo(name = "tags")
    val tags: String = "",

    /** 检索时的额外权重，0 表示普通 */
    @ColumnInfo(name = "weight")
    val weight: Int = 0,

    @ColumnInfo(name = "enabled")
    val enabled: Boolean = true,

    @ColumnInfo(name = "created_at")
    val createdAt: Long = System.currentTimeMillis(),

    @ColumnInfo(name = "updated_at")
    val updatedAt: Long = System.currentTimeMillis()
) {
    companion object {
        const val CATEGORY_PROJECT = "project"
        const val CATEGORY_SKILL = "skill"
        const val CATEGORY_ACHIEVEMENT = "achievement"
        const val CATEGORY_QA = "qa"
        const val CATEGORY_PREFERENCE = "preference"
        const val CATEGORY_PROFILE = "profile"

        val CATEGORIES = listOf(
            CATEGORY_PROJECT,
            CATEGORY_SKILL,
            CATEGORY_ACHIEVEMENT,
            CATEGORY_QA,
            CATEGORY_PREFERENCE,
            CATEGORY_PROFILE
        )
    }
}
