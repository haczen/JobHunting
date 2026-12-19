package com.lulu.agent.agent.knowledge

import android.content.Context
import android.util.Log
import com.lulu.agent.data.repository.ConfigRepository
import com.lulu.agent.data.repository.KnowledgeRepository
import java.io.File

/**
 * 可选的个人档案导入（数据不打包进 APK）。
 *
 * 使用方式：把 profile_seed.json 通过 adb 推到
 *   /sdcard/Android/data/<包名>/files/profile_seed.json
 * App 下次启动时按标题合并条目，基础简历为空时补入，成功后删除文件。
 *
 * 仓库与安装包中不包含任何个人资料。
 */
object ProfileSeeder {

    private const val TAG = "ProfileSeeder"
    private const val FILE_NAME = "profile_seed.json"

    suspend fun importPending(
        context: Context,
        knowledgeRepository: KnowledgeRepository,
        configRepository: ConfigRepository
    ) {
        val candidates = listOfNotNull(
            context.getExternalFilesDir(null)?.let { File(it, FILE_NAME) },
            File(context.filesDir, FILE_NAME)
        )
        val source = candidates.firstOrNull { it.isFile } ?: return

        runCatching {
            val raw = source.readText(Charsets.UTF_8)
            val document = KnowledgeImport.parseJson(raw)
            val result = KnowledgeImport.merge(document, knowledgeRepository, configRepository)
            Log.i(TAG, "档案合并完成: 新增 ${result.imported} 条，已存在 ${result.skipped} 条，个人背景已更新: ${result.profileUpdated}")
            if (source.delete()) Log.i(TAG, "导入文件已删除")
        }.onFailure {
            Log.w(TAG, "档案导入失败，请检查导入文件格式")
        }
    }
}
