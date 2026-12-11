package com.lulu.agent.agent.knowledge

import android.content.Context
import android.util.Log
import com.google.gson.JsonParser
import com.lulu.agent.data.local.entity.KnowledgeEntity
import com.lulu.agent.data.repository.ConfigRepository
import com.lulu.agent.data.repository.KnowledgeRepository
import java.io.File

/**
 * 可选的个人档案导入（数据不打包进 APK）。
 *
 * 使用方式：把 profile_seed.json 通过 adb 推到
 *   /sdcard/Android/data/<包名>/files/profile_seed.json
 * App 下次启动时若知识库与基础简历都为空，则从该文件导入，成功后删除文件。
 *
 * 仓库与安装包中不包含任何个人资料。
 */
object ProfileSeeder {

    private const val TAG = "ProfileSeeder"
    private const val FILE_NAME = "profile_seed.json"

    suspend fun seedIfEmpty(
        context: Context,
        knowledgeRepository: KnowledgeRepository,
        configRepository: ConfigRepository
    ) {
        if (knowledgeRepository.count() > 0 || configRepository.getResumeMarkdown().isNotBlank()) {
            return
        }
        val candidates = listOfNotNull(
            context.getExternalFilesDir(null)?.let { File(it, FILE_NAME) },
            File(context.filesDir, FILE_NAME)
        )
        val source = candidates.firstOrNull { it.isFile } ?: return

        runCatching {
            val raw = source.readText(Charsets.UTF_8)
            val root = JsonParser.parseString(raw).asJsonObject

            if (root.has("knowledge")) {
                var imported = 0
                for (element in root.getAsJsonArray("knowledge")) {
                    val item = element.asJsonObject
                    val title = item.get("title")?.asString.orEmpty().trim()
                    val content = item.get("content")?.asString.orEmpty().trim()
                    if (title.isEmpty() || content.isEmpty()) continue
                    knowledgeRepository.save(
                        KnowledgeEntity(
                            category = item.get("category")?.asString ?: KnowledgeEntity.CATEGORY_PROJECT,
                            title = title,
                            content = content,
                            tags = item.get("tags")?.asString.orEmpty(),
                            weight = item.get("weight")?.asInt ?: 0
                        )
                    )
                    imported++
                }
                Log.i(TAG, "档案导入完成: $imported 条")
            }

            val resume = root.get("resume")?.asString.orEmpty()
            if (resume.isNotBlank() && configRepository.getResumeMarkdown().isBlank()) {
                configRepository.setResumeMarkdown(resume)
                Log.i(TAG, "基础简历导入完成: ${resume.length} 字")
            }
            source.delete()
            Log.i(TAG, "导入文件已删除")
        }.onFailure { error ->
            Log.w(TAG, "档案导入失败: ${error.message}")
        }
    }
}
