package com.lulu.agent.ui.resume

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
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
import com.lulu.agent.ui.theme.CyberGlassTheme
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * 现场生成针对性简历。
 *
 * 输入目标岗位信息（可从岗位详情带入），结合基础简历与知识库素材，
 * 生成一版可直接投递的 Markdown 简历，并支持复制/分享。
 */
class ResumeTailorActivity : AppCompatActivity() {

    private val scope = CoroutineScope(Dispatchers.Main + SupervisorJob())

    private lateinit var titleInput: EditText
    private lateinit var companyInput: EditText
    private lateinit var salaryInput: EditText
    private lateinit var jdInput: EditText
    private lateinit var extraInput: EditText
    private lateinit var outputView: TextView
    private lateinit var statusView: TextView
    private lateinit var generateBtn: TextView
    private lateinit var actionRow: LinearLayout

    private var generated: String = ""

    private val colorTextMain = CyberGlassTheme.textMain
    private val colorTextSub = CyberGlassTheme.textSub
    private val colorPrimary = CyberGlassTheme.primary

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        supportActionBar?.hide()
        CyberGlassTheme.applySystemBars(this)
        buildUi()
        applyIntentExtras()
    }

    override fun onDestroy() {
        super.onDestroy()
        scope.cancel()
    }

    private fun applyIntentExtras() {
        titleInput.setText(intent.getStringExtra(EXTRA_TITLE).orEmpty())
        companyInput.setText(intent.getStringExtra(EXTRA_COMPANY).orEmpty())
        salaryInput.setText(intent.getStringExtra(EXTRA_SALARY).orEmpty())
        jdInput.setText(intent.getStringExtra(EXTRA_JD).orEmpty())
    }

    private fun buildUi() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = CyberGlassTheme.screenBackground(this@ResumeTailorActivity)
        }

        val topBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(16), dp(14), dp(16), dp(8))
        }
        topBar.addView(TextView(this).apply {
            text = "岗位定制简历"
            textSize = 18f
            setTextColor(colorTextMain)
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
        })
        root.addView(topBar)

        val scroll = ScrollView(this)
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), 0, dp(16), dp(28))
        }

        titleInput = input("岗位名称", "如：高级 Android 工程师", singleLine = true)
        companyInput = input("公司名称", "可留空", singleLine = true)
        salaryInput = input("薪资范围", "如：25-40K", singleLine = true)
        jdInput = input("岗位 JD", "粘贴 JD 原文，越完整越准", lines = 5)
        extraInput = input("额外要求", "如：突出性能优化、控制在 1 页（可留空）", lines = 2)

        listOf(titleInput, companyInput, salaryInput, jdInput, extraInput).forEach {
            container.addView(it.parent as View)
        }

        generateBtn = TextView(this).apply {
            text = "生成这一版简历"
            textSize = 15f
            gravity = Gravity.CENTER
            background = CyberGlassTheme.primaryButton(this@ResumeTailorActivity, 14)
            setTextColor(Color.parseColor("#07101E"))
            setPadding(dp(12), dp(12), dp(12), dp(12))
            setOnClickListener { generate() }
            CyberGlassTheme.addPressFeedback(this)
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
            ).apply { topMargin = dp(10) }
        }
        container.addView(generateBtn)

        statusView = TextView(this).apply {
            text = "生成结果仅在本机显示，不会上传到第三方服务器。"
            textSize = 12f
            setTextColor(colorTextSub)
            setPadding(0, dp(10), 0, dp(6))
        }
        container.addView(statusView)

        actionRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            visibility = View.GONE
        }
        val copyBtn = TextView(this).apply {
            text = "复制"
            textSize = 13f
            setTextColor(colorPrimary)
            background = CyberGlassTheme.pill(this@ResumeTailorActivity, CyberGlassTheme.primarySoft)
            setPadding(dp(4), dp(6), dp(18), dp(6))
            setOnClickListener { copyResult() }
            CyberGlassTheme.addPressFeedback(this)
        }
        val shareBtn = TextView(this).apply {
            text = "分享"
            textSize = 13f
            setTextColor(colorPrimary)
            background = CyberGlassTheme.pill(this@ResumeTailorActivity, CyberGlassTheme.secondarySoft, CyberGlassTheme.secondary)
            setPadding(dp(4), dp(6), dp(18), dp(6))
            setOnClickListener { shareResult() }
            CyberGlassTheme.addPressFeedback(this)
        }
        actionRow.addView(copyBtn)
        actionRow.addView(shareBtn)
        container.addView(actionRow)

        outputView = TextView(this).apply {
            textSize = 13f
            setTextColor(colorTextMain)
            setTextIsSelectable(true)
            setPadding(dp(14), dp(12), dp(14), dp(12))
            background = CyberGlassTheme.glassPanel(this@ResumeTailorActivity, 16, CyberGlassTheme.secondary)
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
            ).apply { topMargin = dp(8) }
        }
        container.addView(outputView)

        scroll.addView(container)
        root.addView(scroll, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))
        setContentView(root)
    }

    private fun input(hintText: String, placeholder: String, singleLine: Boolean = false, lines: Int = 1): EditText {
        val wrapper = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, dp(8), 0, 0)
        }
        wrapper.addView(TextView(this).apply {
            text = hintText
            textSize = 12f
            setTextColor(CyberGlassTheme.primary)
        })
        val edit = EditText(this).apply {
            hint = placeholder
            textSize = 13f
            setTextColor(colorTextMain)
            setHintTextColor(colorTextSub)
            background = CyberGlassTheme.inputSurface(this@ResumeTailorActivity, 12)
            val pad = dp(12)
            setPadding(pad, pad, pad, pad)
            if (singleLine) maxLines = 1
            if (lines > 1) {
                minLines = lines
                gravity = Gravity.TOP
            }
        }
        wrapper.addView(edit)
        return edit
    }

    private fun generate() {
        val title = titleInput.text.toString().trim()
        if (title.isBlank()) {
            toast("至少填写岗位名称")
            return
        }
        generateBtn.isEnabled = false
        statusView.text = "正在生成，请稍候…"

        scope.launch {
            val result = withContext(Dispatchers.IO) {
                LuluApp.instance.deepSeekClient.generateTailoredResume(
                    jobTitle = title,
                    companyName = companyInput.text.toString().trim(),
                    salaryText = salaryInput.text.toString().trim(),
                    jobDescription = jdInput.text.toString().trim(),
                    extraInstruction = extraInput.text.toString().trim()
                )
            }
            generateBtn.isEnabled = true
            result.fold(
                onSuccess = { text ->
                    generated = text
                    outputView.text = text
                    actionRow.visibility = View.VISIBLE
                    statusView.text = "已生成，可复制或分享。"
                },
                onFailure = { error ->
                    statusView.text = "生成失败：" + (error.message ?: "未知错误")
                }
            )
        }
    }

    private fun copyResult() {
        if (generated.isBlank()) return
        val manager = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        manager.setPrimaryClip(ClipData.newPlainText("resume", generated))
        toast("已复制到剪贴板")
    }

    private fun shareResult() {
        if (generated.isBlank()) return
        val intent = Intent(Intent.ACTION_SEND).apply {
            type = "text/plain"
            putExtra(Intent.EXTRA_TEXT, generated)
        }
        startActivity(Intent.createChooser(intent, "分享简历"))
    }

    private fun toast(text: String) = Toast.makeText(this, text, Toast.LENGTH_SHORT).show()

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

    companion object {
        const val EXTRA_TITLE = "extra_title"
        const val EXTRA_COMPANY = "extra_company"
        const val EXTRA_SALARY = "extra_salary"
        const val EXTRA_JD = "extra_jd"
    }
}


