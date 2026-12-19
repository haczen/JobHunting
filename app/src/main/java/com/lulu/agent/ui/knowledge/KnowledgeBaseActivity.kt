package com.lulu.agent.ui.knowledge

import android.app.AlertDialog
import android.content.Intent
import android.net.Uri
import android.provider.OpenableColumns
import androidx.activity.result.contract.ActivityResultContracts
import android.graphics.Color
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import com.lulu.agent.LuluApp
import com.lulu.agent.agent.knowledge.KnowledgeImport
import com.lulu.agent.agent.knowledge.KnowledgeImportDocument
import com.lulu.agent.data.pref.AppSettings
import com.lulu.agent.data.pref.EncryptedDataStore
import com.lulu.agent.data.local.entity.KnowledgeEntity
import com.lulu.agent.data.repository.ConfigRepository
import com.lulu.agent.ui.theme.CyberGlassTheme
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * 知识库管理：维护项目、技能、成果、问答等素材。
 *
 * 这些素材会在代聊与简历定制时按岗位相关性被检索引用。
 */
class KnowledgeBaseActivity : AppCompatActivity() {

    private val scope = CoroutineScope(Dispatchers.Main + SupervisorJob())
    private lateinit var listContainer: LinearLayout
    private lateinit var emptyView: TextView
    private lateinit var profileInput: EditText
    private lateinit var configRepository: ConfigRepository

    private val colorBg = CyberGlassTheme.background
    private val colorTextMain = CyberGlassTheme.textMain
    private val colorTextSub = CyberGlassTheme.textSub
    private val colorPrimary = CyberGlassTheme.primary

    private val openDocument = registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        uri?.let { importFrom(it) }
    }



    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        supportActionBar?.hide()
        CyberGlassTheme.applySystemBars(this)
        configRepository = ConfigRepository(
            EncryptedDataStore.getInstance(this),
            AppSettings.getInstance(this)
        )
        buildUi()
        reload()
    }

    override fun onResume() {
        super.onResume()
        if (::profileInput.isInitialized) {
            val latestProfile = configRepository.getResumeMarkdown()
            if (profileInput.text.toString() != latestProfile) profileInput.setText(latestProfile)
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        scope.cancel()
    }

    private fun buildUi() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = CyberGlassTheme.screenBackground(this@KnowledgeBaseActivity)
        }

        val topBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(16), dp(14), dp(16), dp(10))
        }
        topBar.addView(TextView(this).apply {
            text = "个人知识库"
            textSize = 18f
            setTextColor(colorTextMain)
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
        })
        topBar.addView(TextView(this).apply {
            text = "导入"
            textSize = 14f
            setTextColor(colorPrimary)
            background = CyberGlassTheme.pill(this@KnowledgeBaseActivity, CyberGlassTheme.primarySoft)
            setPadding(dp(10), dp(6), dp(10), dp(6))
            setOnClickListener { openFilePicker() }
            CyberGlassTheme.addPressFeedback(this)
        })
        topBar.addView(TextView(this).apply {
            text = "＋ 新增"
            textSize = 14f
            setTextColor(colorPrimary)
            background = CyberGlassTheme.pill(this@KnowledgeBaseActivity, CyberGlassTheme.secondarySoft, CyberGlassTheme.secondary)
            setPadding(dp(10), dp(6), dp(10), dp(6))
            setOnClickListener { showEditor(null) }
            CyberGlassTheme.addPressFeedback(this)
        })
        root.addView(topBar)

        val hint = TextView(this).apply {
            text = "个人背景、简历、项目经历与求职素材集中在这里。代聊会按目标岗位检索匹配内容，不会凭空编造。"
            textSize = 12f
            setTextColor(colorTextSub)
            setPadding(dp(16), 0, dp(16), dp(10))
        }
        root.addView(hint)

        root.addView(buildProfileCard())

        val scroll = ScrollView(this)
        listContainer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), 0, dp(16), dp(32))
        }
        scroll.addView(listContainer)
        root.addView(scroll, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))

        emptyView = TextView(this).apply {
            text = "还没有素材，点右上角「新增」添加第一条。"
            textSize = 13f
            setTextColor(colorTextSub)
            setPadding(dp(16), dp(24), dp(16), dp(24))
            visibility = View.GONE
        }
        root.addView(emptyView)

        setContentView(root)
    }

    private fun buildProfileCard(): View {
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = CyberGlassTheme.glassPanel(this@KnowledgeBaseActivity, 16)
            setPadding(dp(14), dp(12), dp(14), dp(12))
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
            ).apply {
                marginStart = dp(16)
                marginEnd = dp(16)
                bottomMargin = dp(10)
            }
        }
        card.addView(TextView(this).apply {
            text = "个人背景与简历"
            textSize = 15f
            typeface = android.graphics.Typeface.DEFAULT_BOLD
            setTextColor(colorTextMain)
        })
        card.addView(TextView(this).apply {
            text = "作为求职档案主卡片；项目和技能素材会在下方按岗位补充。"
            textSize = 11f
            setTextColor(colorTextSub)
            setPadding(0, dp(4), 0, dp(8))
        })
        profileInput = EditText(this).apply {
            hint = "导入或填写个人背景与简历"
            setText(configRepository.getResumeMarkdown())
            minLines = 5
            maxLines = 12
            gravity = Gravity.TOP or Gravity.START
            textSize = 12f
            setTextColor(colorTextMain)
            setHintTextColor(CyberGlassTheme.textMuted)
            background = CyberGlassTheme.inputSurface(this@KnowledgeBaseActivity, 10)
            val padding = dp(10)
            setPadding(padding, padding, padding, padding)
        }
        card.addView(profileInput, LinearLayout.LayoutParams(-1, -2))
        card.addView(TextView(this).apply {
            text = "保存个人背景"
            textSize = 12f
            gravity = Gravity.CENTER
            setTextColor(colorPrimary)
            background = CyberGlassTheme.pill(this@KnowledgeBaseActivity, CyberGlassTheme.primarySoft)
            setPadding(dp(12), dp(8), dp(12), dp(8))
            layoutParams = LinearLayout.LayoutParams(-2, -2).apply {
                topMargin = dp(8)
            }
            setOnClickListener {
                configRepository.setResumeMarkdown(profileInput.text.toString().trim())
                toast("个人背景已安全保存")
            }
            CyberGlassTheme.addPressFeedback(this)
        })
        return card
    }

    private fun reload() {
        scope.launch {
            val items = withContext(Dispatchers.IO) {
                LuluApp.instance.knowledgeRepository.listAll()
            }
            render(items)
        }
    }

    private fun render(items: List<KnowledgeEntity>) {
        listContainer.removeAllViews()
        emptyView.visibility = if (items.isEmpty()) View.VISIBLE else View.GONE
        items.forEach { entity ->
            listContainer.addView(buildCard(entity))
        }
    }

    private fun buildCard(entity: KnowledgeEntity): View {
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = CyberGlassTheme.glassPanel(this@KnowledgeBaseActivity, 16)
            setPadding(dp(14), dp(12), dp(14), dp(12))
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = dp(10) }

            addView(TextView(this@KnowledgeBaseActivity).apply {
                text = entity.title.ifBlank { "（未命名）" }
                textSize = 15f
                setTextColor(colorTextMain)
                typeface = android.graphics.Typeface.DEFAULT_BOLD
            })
            addView(TextView(this@KnowledgeBaseActivity).apply {
                text = buildString {
                    append(categoryLabel(entity.category))
                    if (entity.tags.isNotBlank()) append(" · ").append(entity.tags)
                    if (!entity.enabled) append(" · 已停用")
                }
                textSize = 11f
                setTextColor(CyberGlassTheme.primary)
                setPadding(0, dp(4), 0, dp(6))
            })
            addView(TextView(this@KnowledgeBaseActivity).apply {
                text = entity.content.take(120)
                textSize = 12f
                setTextColor(colorTextSub)
                maxLines = 3
            })

            val actions = LinearLayout(this@KnowledgeBaseActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                setPadding(0, dp(8), 0, 0)
            }
            actions.addView(actionButton("编辑") { showEditor(entity) })
            actions.addView(actionButton(if (entity.enabled) "停用" else "启用") {
                scope.launch {
                    withContext(Dispatchers.IO) {
                        LuluApp.instance.knowledgeRepository.save(entity.copy(enabled = !entity.enabled))
                    }
                    reload()
                }
            })
            actions.addView(actionButton("删除", danger = true) {
                scope.launch {
                    withContext(Dispatchers.IO) {
                        LuluApp.instance.knowledgeRepository.deleteById(entity.id)
                    }
                    reload()
                }
            })
            addView(actions)
        }
    }

    private fun actionButton(label: String, danger: Boolean = false, onClick: () -> Unit): View {
        return TextView(this).apply {
            text = label
            textSize = 12f
            setTextColor(if (danger) Color.parseColor("#D93026") else colorPrimary)
            background = CyberGlassTheme.pill(
                this@KnowledgeBaseActivity,
                if (danger) CyberGlassTheme.errorSoft else CyberGlassTheme.primarySoft,
                if (danger) CyberGlassTheme.error else CyberGlassTheme.primary
            )
            setPadding(0, dp(4), dp(18), dp(4))
            setOnClickListener { onClick() }
            CyberGlassTheme.addPressFeedback(this)
        }
    }

    private fun showEditor(existing: KnowledgeEntity?) {
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(8), dp(8), dp(8), dp(8))
        }
        val titleInput = EditText(this).apply {
            hint = "标题，如：支付中台重构"
            setText(existing?.title.orEmpty())
            setTextColor(CyberGlassTheme.textMain)
            setHintTextColor(CyberGlassTheme.textMuted)
            background = CyberGlassTheme.inputSurface(this@KnowledgeBaseActivity, 10)
        }
        val tagInput = EditText(this).apply {
            hint = "标签，逗号分隔，如：Kotlin,高并发"
            setText(existing?.tags.orEmpty())
            setTextColor(CyberGlassTheme.textMain)
            setHintTextColor(CyberGlassTheme.textMuted)
            background = CyberGlassTheme.inputSurface(this@KnowledgeBaseActivity, 10)
        }
        val contentInput = EditText(this).apply {
            hint = "具体内容：你做了什么、用了什么技术、量化结果"
            setText(existing?.content.orEmpty())
            minLines = 4
            gravity = Gravity.TOP
            setTextColor(CyberGlassTheme.textMain)
            setHintTextColor(CyberGlassTheme.textMuted)
            background = CyberGlassTheme.inputSurface(this@KnowledgeBaseActivity, 10)
        }
        container.addView(titleInput)
        container.addView(tagInput)
        container.addView(contentInput)

        val dialog = AlertDialog.Builder(this)
            .setTitle(if (existing == null) "新增素材" else "编辑素材")
            .setView(container)
            .setNegativeButton("取消", null)
            .setPositiveButton("保存") { _, _ ->
                val title = titleInput.text.toString().trim()
                if (title.isBlank()) {
                    toast("标题不能为空")
                    return@setPositiveButton
                }
                val entity = (existing ?: KnowledgeEntity(category = KnowledgeEntity.CATEGORY_PROJECT, title = title, content = ""))
                    .copy(
                        title = title,
                        tags = tagInput.text.toString().trim(),
                        content = contentInput.text.toString().trim()
                    )
                scope.launch {
                    withContext(Dispatchers.IO) {
                        LuluApp.instance.knowledgeRepository.save(entity)
                    }
                    reload()
                    toast("已保存")
                }
            }
            .create()
        dialog.setOnShowListener {
            dialog.window?.setBackgroundDrawable(
                CyberGlassTheme.glassPanel(this@KnowledgeBaseActivity, 20, CyberGlassTheme.secondary)
            )
            dialog.getButton(AlertDialog.BUTTON_NEGATIVE)?.setTextColor(CyberGlassTheme.textSub)
            dialog.getButton(AlertDialog.BUTTON_POSITIVE)?.setTextColor(CyberGlassTheme.primary)
        }
        dialog.show()
    }

    private fun openFilePicker() {
        openDocument.launch(arrayOf("application/json", "text/plain", "text/markdown", "application/octet-stream", "text/x-markdown"))
    }

    private fun importFrom(uri: Uri) {
        scope.launch {
            val parsed = withContext(Dispatchers.IO) {
                runCatching {
                    val name = queryDisplayName(uri)
                    val text = contentResolver.openInputStream(uri)
                        ?.bufferedReader()
                        ?.readText()
                        .orEmpty()
                    if (name.endsWith(".json", ignoreCase = true) || text.trimStart('\uFEFF', ' ', '\n', '\r', '\t').startsWith("{")) {
                        KnowledgeImport.parseJson(text)
                    } else {
                        KnowledgeImportDocument(knowledge = chunkText(text, name.ifBlank { "导入素材" }).map { (title, body) ->
                            KnowledgeEntity(title = title, content = body)
                        })
                    }
                }
            }
            parsed.fold(
                onSuccess = { document ->
                    if (document.knowledge.isEmpty() && document.resume.isBlank()) {
                        toast("未读取到内容")
                        return@fold
                    }
                    scope.launch {
                        val result = withContext(Dispatchers.IO) {
                            KnowledgeImport.merge(document, LuluApp.instance.knowledgeRepository, configRepository)
                        }
                        if (result.profileUpdated) profileInput.setText(configRepository.getResumeMarkdown())
                        reload()
                        toast("新增 ${result.imported} 条，跳过重复 ${result.skipped} 条" + if (result.profileUpdated) "，个人背景已更新" else "")
                    }
                },
                onFailure = { error -> toast("导入失败：" + (error.message ?: "未知错误")) }
            )
        }
    }

    private fun queryDisplayName(uri: Uri): String = runCatching {
        contentResolver.query(uri, null, null, null, null)?.use { cursor ->
            val index = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
            if (cursor.moveToFirst() && index >= 0) cursor.getString(index).orEmpty() else ""
        }.orEmpty()
    }.getOrDefault("")

    /** 把整段文本按 Markdown 标题切成素材条目；无标题时整段作为一条 */
    private fun chunkText(text: String, fallbackTitle: String): List<Pair<String, String>> {
        val cleaned = text.replace("\r\n", "\n").trim()
        if (cleaned.isBlank()) return emptyList()

        val items = mutableListOf<Pair<String, String>>()
        var title: String? = null
        val body = StringBuilder()

        fun flush() {
            val content = body.toString().trim()
            if (content.isNotBlank()) {
                items.add((title ?: fallbackTitle).trim() to content)
            }
            title = null
            body.setLength(0)
        }

        for (raw in cleaned.split("\n")) {
            val line = raw.trimEnd()
            if (line.startsWith("#")) {
                flush()
                title = line.trimStart('#').trim()
            } else if (line.isNotBlank()) {
                if (body.isNotEmpty()) body.append("\n")
                body.append(line.trim())
            }
        }
        flush()

        if (items.isEmpty()) {
            items.add(fallbackTitle to cleaned.take(2000))
        } else if (items.all { it.first == fallbackTitle }) {
            // 全是无标题段，避免标题重复，改用首行做标题
            items.indices.forEachIndexed { index, _ ->
                val (t, b) = items[index]
                val firstLine = b.lineSequence().firstOrNull().orEmpty()
                items[index] = (if (firstLine.length <= 30) firstLine else fallbackTitle + " " + (index + 1)) to b
            }
        }
        return items
    }
    private fun categoryLabel(category: String): String = when (category) {
        KnowledgeEntity.CATEGORY_PROFILE -> "个人背景"
        KnowledgeEntity.CATEGORY_SKILL -> "技能"
        KnowledgeEntity.CATEGORY_ACHIEVEMENT -> "成果"
        KnowledgeEntity.CATEGORY_QA -> "问答"
        KnowledgeEntity.CATEGORY_PREFERENCE -> "偏好"
        else -> "项目"
    }

    private fun toast(text: String) = Toast.makeText(this, text, Toast.LENGTH_SHORT).show()

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()
}


